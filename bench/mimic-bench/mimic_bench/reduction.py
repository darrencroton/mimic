"""Reduce one finished run to a calibration spec's statistics, and name the reducer set.

:func:`reduce_run` reads a run's HDF5 output with Mimic's own ``hdf5_reader`` and
``output_schema`` (imported by :func:`mimic_bench.statistics.load_mimic_helpers` from the
``repo_root`` the spec was loaded against), hands each statistic's fields to its kind's ``reduce``
(resolved through ``spec.registry``; this module never names a kind) and collects the results in
spec order. The contract a kind is written against is :mod:`mimic_bench.extensions`'s.

Units. Each property's unit label is read from the run's ``metadata/output_schema.json``. The four
mass labels (:data:`MASS_LABELS`) go through Mimic's ``mass_to_msun`` at the run's own
``Hubble_h`` and arrive in Msun; ``Msun/yr`` (:data:`RATE_LABEL`) is taken as already h-free; any
other label arrives unconverted when the statistic's kind lists it in its ``raw_units``, and is
refused otherwise, naming the property and the label. Every galaxy of the snapshot is passed,
whatever its type, in a read-only array, unless the statistic declares a selection.

Selection. A statistic's ``select`` (:attr:`mimic_bench.calibration_spec.Statistic.selection`)
filters the galaxies before the kind sees any array: each selection property is read at each of the
statistic's snapshots and converted like any property (a mass label to Msun, ``Msun/yr`` as it is),
with :data:`SELECTION_RAW_UNITS` passed unconverted and any other label refused; one mask per
snapshot keeps the galaxies that satisfy every clause (a comparison with NaN is false; a ratio
whose denominator is not positive, or with a value not finite, fails), and every field the kind
receives holds the kept galaxies only, still read-only. The kind is not told, so its counts refer to
the selected galaxies, while the volume stays the simulated box's.

Kinds. A kind's ``reduce`` that raises anything but a ``ReductionError`` (``SystemExit``
included; ``KeyboardInterrupt`` and ``MemoryError`` propagate) is refused as one, naming the
statistic, the kind and the exception's type, as is a result that is not a mapping or that JSON
cannot write with NaN as null. Only the call to ``reduce`` and that check are blamed on the kind:
the core's own work (the unit labels, the conversions, the context) is outside the guard, and a
fault there propagates as the core's. A target kind's model edges must be as many finite, strictly
increasing values as were declared (checked when the spec is loaded, and again here).

Coordinates. A statistic's bin edges are declared in its target's coordinates; they are brought
into model coordinates by its target kind's ``model_coordinate`` at the simulation's ``hubble_h``
(the spec's, at which its witnesses were checked); a statistic without a target declares them in
model coordinates. The volume is the spec's (Mpc/h)^3 volume divided by that ``hubble_h`` cubed.
Both therefore depend on the spec alone and are computable before any run. The run must agree
with the spec: its ``Hubble_h`` and ``BoxSize`` to a relative :data:`RUN_TOLERANCE` (an HDF5
attribute may be a float32 round trip) and its first and last tree file exactly, since the volume
assumes them.

Identity. The reducer set is named by :func:`reducer_set_identity`: the SHA-256 of a canonical
JSON holding the model-side definition (:func:`reducer_set_definition`) and the code mapping
(:func:`code_sha256`): the SHA-256 of each code file the reduction runs, as the frozen table of
:mod:`mimic_bench.code_versions` records it (never read from the file), with the reducer-set code
version when that is above 1, and the SHA-256 of each extension file that registered a statistic
kind the spec uses, as ``extension:<path>``, hashed at spec load. The definition holds, per
statistic, what the core adds whatever the kind (its name, the kind's name, its snapshots in spec
order, the kind's declared ``raw_units``, the model-space edges, and the volume with the box size,
``hubble_h``, ``n_files`` and ``total_files`` it came from) beside the kind's own ``identity``, so
a kind whose ``identity`` leaves its snapshots out still cannot reduce other snapshots under the
same identity; its ``selection``, only when it has one; and the volume once more at its top level.
Observation-side fields (the target's value and error conversions, windows, matches, witnesses,
notes) are not in it, so changing them never invalidates a stored reduction. An edit to a file of
the table enters the code mapping only through a bump of the reducer-set version, which the bump
rule of :mod:`mimic_bench.code_versions` asks for when the edit changes what a reduction computes
(no reduced value is in the identity, so the bump is the only route for that); an edit that changes
the definition itself (a kind's ``identity``, the model-space edges) or such an extension file
changes it directly; and a change to a target kind's ``model_coordinate`` shows in the edges
although target-kind code is not in the mapping.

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
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Mapping

import h5py
import numpy as np
from mimic_bench.calibration_spec import CalibrationSpec, Statistic
from mimic_bench.code_versions import REDUCER_SET, code_digests
from mimic_bench.component_contracts import CoordinateContext
from mimic_bench.extensions import STATISTIC_KIND, Field, ReduceContext, is_strictly_increasing
from mimic_bench.provenance import sha256_bytes
from mimic_bench.reducers import VOLUME_UNITS, ReductionError, physical_volume
from mimic_bench.statistics import MimicHelpers, StatisticError, load_mimic_helpers, property_unit

MASS_LABELS = ("Msun", "Msun/h", "1e10 Msun", "1e10 Msun/h")
"""The schema unit labels converted to h-free Msun by Mimic's ``mass_to_msun``."""

RATE_LABEL = "Msun/yr"
"""The schema unit label taken as already h-free."""

SELECTION_RAW_UNITS = ("dimensionless", "none")
"""The schema unit labels a selection property may have beside the mass labels and ``Msun/yr``;
its values arrive unconverted."""

EXACT_INTEGER_LIMIT = 2**53
"""The largest integer magnitude a selection property may hold: float64, in which the canonical
thresholds are held, represents every integer up to it exactly."""

RUN_TOLERANCE = 1e-6
"""The relative tolerance between the run's ``Hubble_h`` or ``BoxSize`` and the spec's."""

EXTENSION_PREFIX = "extension:"
"""The prefix of an extension file's entry among the hashed code files."""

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
        code: The identity's code mapping (:func:`code_sha256`): each code file's frozen SHA-256
            from :mod:`mimic_bench.code_versions` and each statistic-kind extension file's, by name.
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


def model_edges(spec: CalibrationSpec, statistic: Statistic) -> tuple[float, ...] | None:
    """A statistic's bin edges in model coordinates, or None for a statistic without bins.

    The declared edges go through the statistic's target kind's ``model_coordinate`` at the
    simulation's ``hubble_h``; a statistic without a target declares them in model coordinates.

    Raises:
        ReductionError: Naming the statistic, if the target kind refuses to convert them, or its
            result is not as many finite, strictly increasing edges as were declared.
    """
    if statistic.edges is None:
        return None
    if statistic.target_kind is None:
        return tuple(float(edge) for edge in statistic.edges)
    kind = spec.registry.target_kind(statistic.target_kind)
    try:
        edges = kind.model_coordinate(
            statistic.target, statistic.edges, CoordinateContext(spec.hubble_h)
        )
    except ReductionError as exc:
        raise ReductionError(f"statistic {statistic.name!r}: {exc}") from exc
    except (KeyboardInterrupt, MemoryError):
        raise
    except BaseException as exc:  # a backstop: the loader has already called it once
        raise ReductionError(
            f"statistic {statistic.name!r}: target kind {statistic.target_kind!r}: "
            f"model_coordinate() raised {type(exc).__name__}: {exc}"
        ) from exc
    try:
        converted = [float(edge) for edge in edges]
    except (TypeError, ValueError):
        converted = None
    if (
        converted is None
        or len(converted) != len(statistic.edges)
        or not is_strictly_increasing(converted)
    ):
        raise ReductionError(
            f"statistic {statistic.name!r}: target kind {statistic.target_kind!r} gave model "
            f"edges {edges!r} for the declared {list(statistic.edges)!r}; it must give as many "
            "finite, strictly increasing edges"
        )
    return tuple(converted)


def _volume(spec: CalibrationSpec) -> dict[str, Any]:
    """The volume the reducers divide by, with the box fields it is computed from."""
    box = spec.box
    return {
        "value": physical_volume(box.volume, spec.hubble_h),
        "units": VOLUME_UNITS,
        "box_size": box.box_size,
        "hubble_h": spec.hubble_h,
        "n_files": box.n_files,
        "total_files": box.total_files,
    }


def reducer_set_definition(spec: CalibrationSpec) -> dict[str, Any]:
    """The model-side definition of a spec's reducer set, which its identity hashes.

    Per statistic, in spec order, what the core adds whatever the kind: ``name``, ``kind``, its
    ``snapshots`` (the kind's ``snapshots``, in spec order), the kind's declared ``raw_units``,
    the model-space ``edges`` (None for an unbinned statistic) and the ``volume`` (with the box
    size, ``hubble_h``, ``n_files`` and ``total_files`` it is computed from); and, under
    ``identity``, the kind's own ``identity`` of its definition; then, only for a statistic that
    declares one, its canonical ``selection`` clauses, so a selection-free entry is unchanged. The
    volume again at the top level. Nothing of the observation side.
    """
    volume = _volume(spec)
    entries = []
    for statistic in spec.statistics:
        kind = spec.registry.statistic_kind(statistic.kind)
        entry = {
            "name": statistic.name,
            "kind": statistic.kind,
            "snapshots": list(statistic.snapshots),
            "raw_units": list(kind.raw_units(statistic.definition)),
            "edges": _list_or_none(model_edges(spec, statistic)),
            "volume": dict(volume),
            "identity": _plain(kind.identity(statistic.definition)),
        }
        if statistic.selection is not None:
            entry["selection"] = _plain(statistic.selection)
        entries.append(entry)
    return {"statistics": entries, "volume": volume}


def _plain(document: Any) -> Any:
    """A JSON-able document with every tuple as a list, as the canonical JSON writes it."""
    return json.loads(json.dumps(document, allow_nan=False))


def _list_or_none(values: tuple[float, ...] | None) -> list[float] | None:
    return None if values is None else list(values)


def reduction_extension_hashes(spec: CalibrationSpec) -> dict[str, str]:
    """The SHA-256 of each extension file that registered a statistic kind the spec uses, by
    ``extension:<path>``."""
    files = dict(spec.extension_hashes)
    hashes = {}
    for statistic in spec.statistics:
        source = spec.registry.entry(STATISTIC_KIND, statistic.kind).source
        if source in files:
            hashes[f"{EXTENSION_PREFIX}{source}"] = files[source]
    return hashes


def code_sha256(spec: CalibrationSpec, helpers: MimicHelpers) -> dict[str, str]:
    """The reducer-set identity's code mapping: the frozen SHA-256 of each code file the reduction
    runs (Mimic's two helpers among them) and the reducer-set code version above 1
    (:func:`mimic_bench.code_versions.code_digests`), then the SHA-256 of each extension file that
    registered a statistic kind the spec uses. No code file is read.

    ``helpers`` is unused: Mimic's helpers are rows of the frozen table. It is kept so the
    signature does not change.
    """
    digests = code_digests(REDUCER_SET)
    digests.update(reduction_extension_hashes(spec))
    return digests


def _canonical(document: Any) -> str:
    """The canonical JSON of a document: sorted keys, no whitespace, floats as ``repr``."""
    return json.dumps(document, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _identity(definition: dict[str, Any], code: dict[str, str]) -> str:
    """The SHA-256 of the canonical JSON of a definition and its code files' SHA-256s."""
    document = {"definition": definition, "code": code}
    return sha256_bytes(_canonical(document).encode("utf-8"))


def reducer_set_identity(spec: CalibrationSpec, helpers: MimicHelpers) -> str:
    """The reducer set's identity: the SHA-256 of its definition and its code mapping.

    It depends on the spec and the frozen code table alone, so it is known before any run.
    ``helpers`` is unused (see :func:`code_sha256`); it is kept so the signature does not change.
    """
    return _identity(reducer_set_definition(spec), code_sha256(spec, helpers))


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


def _read_snapshots(
    spec: CalibrationSpec, helpers: MimicHelpers, master: Path, run: RunInfo
) -> dict[int, np.ndarray]:
    """Read every snapshot the statistics use, with the union of the properties their kinds
    read and their selections test."""
    wanted: dict[int, set[str]] = {}
    for statistic in spec.statistics:
        kind = spec.registry.statistic_kind(statistic.kind)
        for snapshot in kind.snapshots(statistic.definition):
            names = wanted.setdefault(snapshot, set())
            names.update(kind.properties(statistic.definition))
            for clause in statistic.selection or ():
                names.update(clause.get("ratio") or (clause["property"],))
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


def _read_only(values: np.ndarray) -> np.ndarray:
    """A read-only float64 array of ``values`` (a view, or a copy when the type differs), so a
    kind that changes it in place raises instead of altering another statistic's input."""
    array = np.asarray(values, dtype=np.float64).view()
    array.setflags(write=False)
    return array


def _field(
    values: np.ndarray,
    label: str,
    raw_units: tuple[str, ...],
    run: RunInfo,
    helpers: MimicHelpers,
    where: str,
) -> Field:
    """One property as a kind receives it: converted to h-free units when the core knows its
    label, unconverted when the kind lists the label in ``raw_units``, refused otherwise."""
    values = np.asarray(values, dtype=np.float64)
    if label in MASS_LABELS:
        converted = np.asarray(helpers.output_schema.mass_to_msun(values, label, run.hubble_h))
        return Field(_read_only(converted), label, "Msun", True)
    if label == RATE_LABEL:
        return Field(_read_only(values), label, RATE_LABEL, True)
    if label in raw_units:
        return Field(_read_only(values), label, label, False)
    raise ReductionError(
        f"{where}: unit label {label!r} is not supported (a mass label {list(MASS_LABELS)} or "
        f"{RATE_LABEL!r}, or a label the statistic's kind lists in raw_units: {list(raw_units)})"
    )


def _selection_mask(
    statistic: Statistic,
    galaxies: np.ndarray,
    output_dir: Path,
    snapshot: int,
    run: RunInfo,
    helpers: MimicHelpers,
) -> np.ndarray:
    """One boolean per galaxy of a snapshot: True when it satisfies every clause of the
    statistic's selection, each property in converted units.

    A comparison with NaN is false; a ratio is NaN, so false, where its denominator is not positive
    or either value is not finite.

    Raises:
        ReductionError: Naming the property and the label, for a label that is not a mass label,
            ``Msun/yr`` or one of :data:`SELECTION_RAW_UNITS`; naming the property, for integer
            values beyond :data:`EXACT_INTEGER_LIMIT` in magnitude, which float64 cannot compare
            exactly.
    """

    def converted(name: str) -> np.ndarray:
        at = f"selection property {name} at snapshot {snapshot}"
        try:
            label = property_unit(output_dir, name)
        except StatisticError as exc:
            raise ReductionError(f"{at}: {exc}") from exc
        if label not in (*MASS_LABELS, RATE_LABEL, *SELECTION_RAW_UNITS):
            raise ReductionError(
                f"{at}: unit label {label!r} is not supported for a selection (a mass label, "
                f"{RATE_LABEL!r} or one of {list(SELECTION_RAW_UNITS)})"
            )
        raw = galaxies[name]
        if np.issubdtype(raw.dtype, np.integer) and raw.size:
            if raw.max() > EXACT_INTEGER_LIMIT or raw.min() < -EXACT_INTEGER_LIMIT:
                raise ReductionError(
                    f"{at}: integer values beyond 2**53 in magnitude cannot be selected exactly"
                )
        return _field(raw, label, SELECTION_RAW_UNITS, run, helpers, at).values

    count = len(galaxies)
    mask = np.ones(count, dtype=bool)
    for clause in statistic.selection or ():
        if "ratio" in clause:
            numerator, denominator = (converted(name) for name in clause["ratio"])
            usable = np.isfinite(numerator) & np.isfinite(denominator) & (denominator > 0)
            subject = np.full(count, np.nan)
            np.divide(numerator, denominator, out=subject, where=usable)
        else:
            subject = converted(clause["property"])
        with np.errstate(invalid="ignore"):
            if "in" in clause:
                mask &= np.isin(subject, clause["in"])
            elif "above" in clause:
                mask &= subject > clause["above"]
            else:
                mask &= subject < clause["below"]
    return mask


def _kind_result(result: Any) -> dict[str, Any]:
    """A kind's ``reduce`` result, checked: a mapping that serialises as JSON with every NaN
    written as null (:func:`reduction_json`'s rule).

    Raises:
        ReductionError: If it is not a mapping, or holds a value JSON cannot write (an infinity, an
            object).
    """
    if not isinstance(result, Mapping):
        raise ReductionError(f"reduce() returned {type(result).__name__}, not a mapping")
    result = dict(result)
    try:
        json.dumps(_jsonable(result), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ReductionError(f"reduce() returned a result JSON cannot write ({exc})") from exc
    return result


def _reduce_with_kind(
    kind: Any,
    statistic: Statistic,
    fields: dict[int, dict[str, Field]],
    context: ReduceContext,
    where: str,
) -> dict[str, Any]:
    """Call the kind's ``reduce`` and check its result; only this is blamed on the kind.

    The core's own work (reading the unit labels, converting the fields, building the context) is
    done before, outside this guard, so a fault there propagates as the core's.

    Raises:
        ReductionError: Naming ``where`` (the output and the statistic), if ``reduce`` raises a
            ``ReductionError``, or raises anything else (``SystemExit`` included) except
            ``KeyboardInterrupt`` and ``MemoryError``, which propagate, or its result breaks
            :func:`_kind_result`.
    """
    try:
        return _kind_result(kind.reduce(statistic.definition, fields, context))
    except ReductionError as exc:
        raise ReductionError(f"{where}: {exc}") from exc
    except (KeyboardInterrupt, MemoryError):
        raise
    except BaseException as exc:  # a kind's own fault, refused as a failed reduction
        raise ReductionError(
            f"{where}: statistic kind {statistic.kind!r} raised {type(exc).__name__}: {exc}"
        ) from exc


def reduce_run(spec: CalibrationSpec, output_dir: Path, run_info: RunInfo) -> Reduction:
    """Reduce one finished run to every statistic of a calibration spec.

    Args:
        spec: The loaded calibration spec; its ``repo_root`` is the Mimic root the helpers are
            imported from, and its ``registry`` resolves each statistic's kind.
        output_dir: The run's output directory (holding the master file and ``metadata/``).
        run_info: What the run recorded about itself (:func:`read_run_info`).

    Returns:
        The :class:`Reduction`: per statistic, the mapping its kind's ``reduce`` returns (for the
        built-in kinds, :mod:`mimic_bench.statistic_kinds` lists it).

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
    code = code_sha256(spec, helpers)
    identity = _identity(definition, code)
    volume = definition["volume"]["value"]
    master = output_dir / run_info.master_name
    catalogues = _read_snapshots(spec, helpers, master, run_info)

    results: dict[str, dict[str, Any]] = {}
    for statistic, entry in zip(spec.statistics, definition["statistics"], strict=True):
        where = f"{output_dir}: statistic {statistic.name!r}"
        kind = spec.registry.statistic_kind(statistic.kind)
        raw_units = tuple(kind.raw_units(statistic.definition))
        snapshots = kind.snapshots(statistic.definition)
        try:
            fields: dict[int, dict[str, Field]] = {}
            for snapshot in snapshots:
                fields[snapshot] = {}
                for name in kind.properties(statistic.definition):
                    at = f"{name} at snapshot {snapshot}"
                    try:
                        label = property_unit(output_dir, name)
                    except StatisticError as exc:
                        raise ReductionError(f"{at}: {exc}") from exc
                    fields[snapshot][name] = _field(
                        catalogues[snapshot][name], label, raw_units, run_info, helpers, at
                    )
                if statistic.selection is not None:
                    mask = _selection_mask(
                        statistic, catalogues[snapshot], output_dir, snapshot, run_info, helpers
                    )
                    fields[snapshot] = {
                        name: replace(field, values=_read_only(field.values[mask]))
                        for name, field in fields[snapshot].items()
                    }
            context = ReduceContext(
                volume=volume,
                hubble_h=spec.hubble_h,
                box_size=spec.box.box_size,
                box_size_h_free=spec.box.box_size / spec.hubble_h,
                first_file=spec.box.first_file,
                last_file=spec.box.last_file,
                total_files=spec.box.total_files,
                redshifts=dict(zip(statistic.snapshots, statistic.redshifts, strict=True)),
                edges=None if entry["edges"] is None else tuple(entry["edges"]),
            )
        except ReductionError as exc:
            raise ReductionError(f"{where}: {exc}") from exc
        results[statistic.name] = _reduce_with_kind(kind, statistic, fields, context, where)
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
