"""Load and validate a fit definition: which statistics a calibration fits, and how.

A fit definition names, for one calibration spec, the statistics a fit compares with their targets,
the columns of each it uses, how each column's observational error is made and how much each
statistic counts. It is a YAML mapping with three keys, all required::

    name: <a name>
    statistics:
      - name: <a spec statistic with a target, not held back>
        weight: <a number > 0>
        sigma_disc: <a number >= 0, in the statistic's output space>
        error_model: {kind: <a registered error model>, <its keys>}
        mask: {columns: [<label>, ...]} | {centres: [<centre>, ...]} | {snapshots: [<snap>, ...]}
    implausibility_cut: <a number > 0>

``mask`` names the columns used (:func:`mimic_bench.component_contracts.target_columns`): by
label (a bin's ``"[lo, hi)"`` of its declared edges, a snapshot's ``"snapNNN"``), by declared bin
centre (matched to :data:`CENTRE_TOLERANCE`, which must match exactly one bin; bins only) or by
snapshot (snapshot columns only). Every named column must exist, and none may be named twice.

The loader resolves the error model through the spec's registry and decides compatibility from
the components' attributes alone: the statistic's target must ``provide`` every capability the
model ``requires``, and the table scale (the one scale of the table columns the model resolved by
name through its context's ``column``, which must equal its parsed ``table_scale``) with the
statistic's output scale must be one of its ``scales``; each refusal names both. The parsed
target's ``table_columns``, ``files`` and ``components``, the error model's ``requires`` and
``scales``, and every observed value and sigma (real numbers) are checked against their contracts
before use; a breach is an ExtensionError naming the component and its file. It then calls the
target kind's ``observed`` for every column of the statistic, and refuses a masked column whose
target value is NaN (a non-positive linear table value in a log10 output space, say) or whose
sigma is not finite or is negative (a sparse bootstrap bin, a missing table error), naming the
column and why.

The identity (:attr:`FitDefinition.identity`) is the SHA-256 of the canonical JSON of the loaded
definition, each masked column's observed value, sigma and provenance (which holds the target
block as parsed), the SHA-256 of each table CSV and sidecar the targets read, and the SHA-256 of
the code it depends on (:data:`CODE_FILES` and each extension file that registered a target kind,
target function or error model it uses). So an edit to a table, its sidecar or the spec's target
block changes it.

The YAML is read by the bench's strict loader (YAML 1.2 core-schema scalars; a repeated or
non-scalar key refused). Every refusal raises :class:`FitDefinitionError`, a ``ValueError`` whose
message starts with the fit-definition file and names the dotted key at fault; a component that
raises or breaks its contract raises :class:`~mimic_bench.extensions.ExtensionError`, also
starting with the file.

Usage:
    fit = load_fit_definition(Path("specs/x-fit.yaml"), spec)
    for column in fit.observed("some_statistic"):
        column.column.label, column.value, column.sigma
"""

from __future__ import annotations

import hashlib
import math
import numbers
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, NoReturn, Sequence

import yaml
from mimic_bench import component_contracts, error_models, target_kinds
from mimic_bench.calibration_spec import (
    CalibrationSpec,
    Statistic,
    _check_keys,
    _integer,
    _list,
    _mapping,
    _number,
    _one_line,
    _Refusal,
    _text,
)
from mimic_bench.component_contracts import (
    ErrorModelUse,
    ObservedColumn,
    ObservedError,
    TableColumn,
    TargetColumn,
    canonical_json,
    target_columns,
)
from mimic_bench.extensions import COMPONENT_TYPES, ERROR_MODEL, TARGET_KIND, ExtensionError
from mimic_bench.spec import SpecError, _CoreSchemaLoader

TOP_LEVEL_KEYS = ("name", "statistics", "implausibility_cut")
"""A fit definition's keys, all required."""

STATISTIC_KEYS = ("name", "weight", "sigma_disc", "error_model", "mask")
"""The keys of each ``statistics`` entry, all required."""

MASK_KEYS = ("columns", "centres", "snapshots")
"""The ways a mask names columns; a mask gives exactly one."""

CENTRE_TOLERANCE = 1e-6
"""A mask centre names the bin whose declared centre it equals to this."""

CODE_FILES = {
    "fit_definition.py": Path(__file__).resolve(),
    "target_kinds.py": Path(target_kinds.__file__).resolve(),
    "error_models.py": Path(error_models.__file__).resolve(),
    "component_contracts.py": Path(component_contracts.__file__).resolve(),
}
"""The code the fit-definition identity hashes, by name."""


class FitDefinitionError(ValueError):
    """A fit definition that is malformed or disagrees with the spec it is read against."""


@dataclass(frozen=True)
class FitStatistic:
    """One statistic of a fit definition.

    Attributes:
        name: The spec statistic.
        weight: How much it counts (> 0).
        sigma_disc: The model-discrepancy sigma, in the statistic's output space (>= 0).
        error_model: The error model parsed for it.
        mask: The labels of the columns used, in the statistic's column order.
        observed: Each masked column's target value, sigma and provenance, in that order.
        notes: The target's statistic-level reports (non-positive values counted, say).
    """

    name: str
    weight: float
    sigma_disc: float
    error_model: ErrorModelUse
    mask: tuple[str, ...]
    observed: tuple[ObservedColumn, ...]
    notes: tuple[str, ...]


@dataclass(frozen=True)
class FitDefinition:
    """A loaded fit definition.

    Attributes:
        source: The fit-definition file.
        name: Its name.
        statistics: Its statistics, in file order.
        implausibility_cut: The implausibility above which a point is ruled out (> 0).
        identity: The SHA-256 described in the module docstring.
        identity_document: The canonical JSON-able document :attr:`identity` hashes.
        spec: The calibration spec it was read against.
    """

    source: Path
    name: str
    statistics: tuple[FitStatistic, ...]
    implausibility_cut: float
    identity: str
    identity_document: Mapping[str, Any] = field(compare=False, repr=False)
    spec: CalibrationSpec = field(compare=False, repr=False)

    def statistic(self, name: str) -> FitStatistic:
        """The fit's statistic called ``name``.

        Raises:
            KeyError: If the fit has no such statistic.
        """
        for statistic in self.statistics:
            if statistic.name == name:
                return statistic
        raise KeyError(f"fit definition {self.name!r} has no statistic {name!r}")

    def observed(self, statistic: str) -> tuple[ObservedColumn, ...]:
        """Each masked column of ``statistic``: the target's value and sigma (through the target
        kind's ``observed`` and the error model) and the provenance.

        Raises:
            KeyError: If the fit has no such statistic.
        """
        return self.statistic(statistic).observed


def load_fit_definition(path: Path, spec: CalibrationSpec) -> FitDefinition:
    """Read and validate a fit definition against a loaded calibration spec.

    Args:
        path: The fit-definition file.
        spec: The calibration spec whose statistics, targets and registry it uses.

    Returns:
        The validated fit definition.

    Raises:
        FitDefinitionError: On any refusal described in the module docstring; the message starts
            with ``path`` and names the dotted key at fault.
        ExtensionError: If a component raises or breaks its contract; the message starts with
            ``path``.
    """
    path = Path(path)
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise FitDefinitionError(f"{path}: cannot read fit definition ({exc.strerror})") from exc
    try:
        raw = yaml.load(data.decode("utf-8"), Loader=_CoreSchemaLoader)  # a SafeLoader subclass
    except (UnicodeDecodeError, yaml.YAMLError, SpecError) as exc:
        raise FitDefinitionError(f"{path}: not a valid fit definition ({exc})") from exc
    try:
        return _parse(raw, path, spec)
    except _Refusal as exc:
        raise FitDefinitionError(f"{path}: {exc}") from exc


def _join(path: str, key: str) -> str:
    """The dotted key ``key`` below ``path`` (``path`` itself for an empty key)."""
    return f"{path}.{key}" if key else path


class _ErrorModelContext:
    """The :class:`~mimic_bench.component_contracts.ErrorModelParseContext` an error model's
    ``parse`` receives; every refusal names the fit-definition file and the dotted key."""

    def __init__(
        self, source: Path, path: str, statistic: Statistic, columns: Mapping[str, TableColumn]
    ) -> None:
        self.source = source
        self.path = path
        self.statistic = statistic.name
        self.output_scale = statistic.needs.value_scale
        self._columns = columns
        self.resolved: list[TableColumn] = []
        """Every table column the model resolved by name (its error columns), in order."""

    def refuse(self, key: str, message: str) -> NoReturn:
        raise FitDefinitionError(f"{self.source}: {_join(self.path, key)}: {message}")

    def _call(self, helper: Callable[..., Any], value: Any, key: str, **keywords: Any) -> Any:
        try:
            return helper(value, _join(self.path, key), **keywords)
        except _Refusal as exc:
            raise FitDefinitionError(f"{self.source}: {exc}") from exc

    def check_keys(
        self, entry: Mapping[str, Any], required: Sequence[str], optional: Sequence[str] = ()
    ) -> None:
        try:
            _check_keys(dict(entry), self.path, required, optional)
        except _Refusal as exc:
            raise FitDefinitionError(f"{self.source}: {exc}") from exc

    def number(self, value: Any, key: str) -> float:
        return self._call(_number, value, key)

    def integer(self, value: Any, key: str, *, minimum: int) -> int:
        return self._call(_integer, value, key, minimum=minimum)

    def sequence(self, value: Any, key: str) -> list:
        return self._call(_list, value, key)

    def one_line(self, value: Any, key: str) -> str:
        return self._call(_one_line, value, key)

    def column(self, value: Any, key: str) -> TableColumn:
        name = self._call(_text, value, key)
        if name not in self._columns:
            declared = ", ".join(self._columns) or "none"
            self.refuse(
                key,
                f"column {name!r} is not declared by statistic {self.statistic!r}'s target "
                f"(declared: {declared}); an error model reads only the columns its roles or "
                "columns: name",
            )
        self.resolved.append(self._columns[name])
        return self._columns[name]

    def role(self, role: str) -> TableColumn | None:
        return next((c for c in self._columns.values() if c.role == role), None)


def _parsed_target(
    statistic: Statistic, spec: CalibrationSpec, source: Path, path: str
) -> Mapping[str, TableColumn]:
    """Check a statistic's parsed target against the ParsedTarget contract; its table columns.

    Raises:
        ExtensionError: Naming the fit file, ``path`` and the target kind with the file that
            registered it, if ``table_columns``, ``files`` or ``components`` is malformed: a
            mapping to :class:`~mimic_bench.component_contracts.TableColumn`; a tuple of
            ``(path, sha256)`` pairs of strings, the digest 64 lowercase hex digits; a tuple of
            ``(component type, name)`` pairs naming components the spec's registry holds.
    """
    registry = spec.registry
    origin = registry.entry(TARGET_KIND, statistic.target_kind).source
    where = f"{source}: {path}: target kind {statistic.target_kind!r} ({origin})"
    target = statistic.target
    columns = getattr(target, "table_columns", None)
    if not isinstance(columns, Mapping) or not all(
        isinstance(column, TableColumn) for column in columns.values()
    ):
        raise ExtensionError(
            f"{where}: the parsed target's table_columns is {columns!r}, not a mapping to "
            "TableColumn (the ParsedTarget contract)"
        )
    files = getattr(target, "files", None)
    if not isinstance(files, tuple) or not all(
        isinstance(entry, tuple)
        and len(entry) == 2
        and isinstance(entry[0], str)
        and entry[0]
        and isinstance(entry[1], str)
        and re.fullmatch(r"[0-9a-f]{64}", entry[1])
        for entry in files
    ):
        raise ExtensionError(
            f"{where}: the parsed target's files is {files!r}, not a tuple of (path, sha256) "
            "pairs (the ParsedTarget contract)"
        )
    components = getattr(target, "components", None)
    if not isinstance(components, tuple) or not all(
        isinstance(entry, tuple)
        and len(entry) == 2
        and entry[0] in COMPONENT_TYPES
        and isinstance(entry[1], str)
        and registry.has(entry[0], entry[1])
        for entry in components
    ):
        raise ExtensionError(
            f"{where}: the parsed target's components is {components!r}, not a tuple of "
            "(component type, name) pairs the spec's registry holds (the ParsedTarget contract)"
        )
    return columns


def _component(where: str, method: str, call: Callable[[], Any]) -> Any:
    """Call a component's method while the fit definition is loaded.

    A :class:`FitDefinitionError`, ``KeyboardInterrupt`` and ``MemoryError`` pass through; an
    :class:`~mimic_bench.component_contracts.ObservedError` is the target's refusal and is
    raised as a :class:`FitDefinitionError` naming ``where``; any other exception is refused as
    an :class:`~mimic_bench.extensions.ExtensionError` naming ``where`` and the method.
    """
    try:
        return call()
    except (FitDefinitionError, KeyboardInterrupt, MemoryError):
        raise
    except ObservedError as exc:
        raise FitDefinitionError(f"{where}: {exc}") from exc
    except BaseException as exc:
        raise ExtensionError(f"{where}: {method} raised {type(exc).__name__}: {exc}") from exc


def _find_statistic(raw: Any, path: str, spec: CalibrationSpec) -> Statistic:
    """The spec statistic ``raw`` names, refusing one without a target or held back."""
    name = _text(raw, path)
    statistic = next((s for s in spec.statistics if s.name == name), None)
    if statistic is None:
        names = ", ".join(s.name for s in spec.statistics)
        raise _Refusal(f"{path}: {name!r} is not a statistic of {spec.source} ({names})")
    if statistic.target_kind is None:
        raise _Refusal(f"{path}: statistic {name!r} has no target, so it cannot enter a fit")
    if statistic.held_back:
        raise _Refusal(
            f"{path}: statistic {name!r} is held back (held_back: true in {spec.source}), so it "
            "cannot enter a fit"
        )
    return statistic


def _parse_error_model(
    raw: Any,
    path: str,
    statistic: Statistic,
    spec: CalibrationSpec,
    source: Path,
    columns: Mapping[str, TableColumn],
) -> ErrorModelUse:
    """Resolve, check and parse a statistic's error model (see the module docstring)."""
    raw = _mapping(raw, path)
    if "kind" not in raw:
        raise _Refusal(f"{path}.kind: required key is missing")
    registry = spec.registry
    names = registry.names(ERROR_MODEL)
    name = raw["kind"]
    if not isinstance(name, str) or name not in names:
        raise _Refusal(f"{path}.kind: must be one of {', '.join(names)}, found {name!r}")
    component = registry.error_model(name)
    model_source = registry.entry(ERROR_MODEL, name).source
    _check_model_attributes(component, f"{source}: {path}: error model {name!r} ({model_source})")
    target_kind = registry.target_kind(statistic.target_kind)
    target_source = registry.entry(TARGET_KIND, statistic.target_kind).source
    where_target = f"{source}: {path}: target kind {statistic.target_kind!r} ({target_source})"
    provides = _component(
        where_target, "provides()", lambda: target_kind.provides(statistic.target)
    )
    if not _is_name_set(provides):
        raise ExtensionError(f"{where_target}: provides() gave {provides!r}, not a set of names")
    missing = sorted(set(component.requires) - set(provides))
    if missing:
        raise _Refusal(
            f"{path}.kind: error model {name!r} ({model_source}) requires {', '.join(missing)}, "
            f"which statistic {statistic.name!r}'s target kind {statistic.target_kind!r} "
            f"({target_source}) does not provide (it provides: "
            f"{', '.join(sorted(provides)) or 'none'})"
        )
    where_model = f"{source}: {path}: error model {name!r} ({model_source})"
    context = _ErrorModelContext(source, path, statistic, columns)
    body = {key: value for key, value in raw.items() if key != "kind"}
    model = _component(
        where_model, "parse()", lambda: component.parse(body, statistic.target, context)
    )
    table_scale = getattr(model, "table_scale", "absent")
    provenance = getattr(model, "provenance", None)
    try:
        canonical_json(dict(provenance))
    except (TypeError, ValueError):
        raise ExtensionError(
            f"{where_model}: parse() gave a model whose provenance is {provenance!r}, not "
            "canonical JSON-able data (the ParsedErrorModel contract)"
        ) from None
    if table_scale == "absent":
        raise ExtensionError(f"{where_model}: parse() gave a model without a table_scale")
    resolved = ", ".join(f"{c.name} ({c.scale})" for c in context.resolved) or "none"
    scales = {column.scale for column in context.resolved}
    if len(scales) > 1:
        raise ExtensionError(
            f"{where_model}: parse() resolved table columns of several scales ({resolved}); "
            "the columns one error model reads share one scale"
        )
    derived = next(iter(scales)) if scales else None
    if table_scale != derived:
        raise ExtensionError(
            f"{where_model}: parse() reports the table scale {table_scale!r}, but the table "
            f"columns it resolved by name through its context ({resolved}) give {derived!r}"
        )
    pair = (derived, statistic.needs.value_scale)
    if pair not in component.scales:
        supported = ", ".join(f"({t}, {o})" for t, o in sorted(component.scales, key=str))
        raise _Refusal(
            f"{path}.kind: error model {name!r} ({model_source}) does not support the table scale "
            f"{table_scale} with statistic {statistic.name!r}'s output scale "
            f"{statistic.needs.value_scale} (target kind {statistic.target_kind!r}); it supports "
            f"(table scale, output scale) {supported}"
        )
    return ErrorModelUse(name=name, source=model_source, component=component, model=model)


def _is_name_set(value: Any) -> bool:
    """True for a set or frozenset of strings."""
    return isinstance(value, (set, frozenset)) and all(isinstance(item, str) for item in value)


def _check_model_attributes(component: Any, where: str) -> None:
    """Refuse an error model whose ``requires`` is not a set of names or whose ``scales`` is not a
    set of ``(table scale or None, output scale)`` string pairs (the ErrorModel contract).

    Raises:
        ExtensionError: Naming ``where`` (the model and the file that registered it).
    """
    if not _is_name_set(component.requires):
        raise ExtensionError(
            f"{where}: requires is {component.requires!r}, not a set of capability names (the "
            "ErrorModel contract)"
        )
    scales = component.scales
    if not isinstance(scales, (set, frozenset)) or not all(
        isinstance(pair, tuple)
        and len(pair) == 2
        and (pair[0] is None or isinstance(pair[0], str))
        and isinstance(pair[1], str)
        for pair in scales
    ):
        raise ExtensionError(
            f"{where}: scales is {scales!r}, not a set of (table scale or None, output scale) "
            "string pairs (the ErrorModel contract)"
        )


def _is_real(value: Any) -> bool:
    """True for a real number (a numpy float included); a boolean is not one."""
    return isinstance(value, numbers.Real) and not isinstance(value, bool)


def _parse_mask(raw: Any, path: str, columns: tuple[TargetColumn, ...]) -> tuple[str, ...]:
    """The labels of the masked columns, in the statistic's column order."""
    raw = _mapping(raw, path)
    given = [key for key in raw if key in MASK_KEYS]
    _check_keys(raw, path, (), MASK_KEYS)
    if len(given) != 1:
        raise _Refusal(f"{path}: give exactly one of {', '.join(MASK_KEYS)}")
    key = given[0]
    where = f"{path}.{key}"
    chosen: list[TargetColumn] = []
    for index, value in enumerate(_list(raw[key], where)):
        at = f"{where}[{index}]"
        if key == "columns":
            label = _text(value, at)
            column = next((c for c in columns if c.label == label), None)
            if column is None:
                labels = ", ".join(c.label for c in columns)
                raise _Refusal(f"{at}: the statistic has no column {label!r} (columns: {labels})")
        elif key == "centres":
            centre = _number(value, at)
            if columns[0].centre is None:
                raise _Refusal(f"{at}: the statistic's columns are snapshots, not bins")
            near = [c for c in columns if abs(c.centre - centre) <= CENTRE_TOLERANCE]
            if not near:
                centres = ", ".join(f"{c.centre:.6g}" for c in columns)
                raise _Refusal(
                    f"{at}: no bin has the declared centre {centre!r} (to {CENTRE_TOLERANCE:g}; "
                    f"centres: {centres})"
                )
            if len(near) > 1:
                labels = " and ".join(repr(c.label) for c in near)
                raise _Refusal(
                    f"{at}: the centre {centre!r} matches the declared centres of {labels} (to "
                    f"{CENTRE_TOLERANCE:g}); name one column by its label"
                )
            column = near[0]
        else:
            snapshot = _integer(value, at, minimum=0)
            if columns[0].snapshot is None:
                raise _Refusal(f"{at}: the statistic's columns are bins, not snapshots")
            column = next((c for c in columns if c.snapshot == snapshot), None)
            if column is None:
                snapshots = ", ".join(str(c.snapshot) for c in columns)
                raise _Refusal(
                    f"{at}: the statistic has no snapshot {snapshot} (snapshots: {snapshots})"
                )
        if column in chosen:
            raise _Refusal(f"{at}: names column {column.label!r} a second time")
        chosen.append(column)
    return tuple(column.label for column in columns if column in chosen)


def _observe(
    statistic: Statistic,
    use: ErrorModelUse,
    columns: tuple[TargetColumn, ...],
    mask: tuple[str, ...],
    path: str,
    spec: CalibrationSpec,
    source: Path,
) -> tuple[tuple[ObservedColumn, ...], tuple[str, ...]]:
    """The masked columns' observed values, each refused unless its value is finite and its
    sigma finite and non-negative."""
    target_kind = spec.registry.target_kind(statistic.target_kind)
    target_source = spec.registry.entry(TARGET_KIND, statistic.target_kind).source
    where = f"{source}: {path}: target kind {statistic.target_kind!r} ({target_source})"
    observed = _component(
        where, "observed()", lambda: target_kind.observed(statistic.target, columns, use)
    )
    given = getattr(observed, "columns", None)
    if (
        not isinstance(given, tuple)
        or len(given) != len(columns)
        or any(
            not isinstance(entry, ObservedColumn) or entry.column != column
            for entry, column in zip(given, columns, strict=True)
        )
    ):
        raise ExtensionError(
            f"{where}: observed() must give one ObservedColumn per target column, in order"
        )
    for entry in given:
        if not _is_real(entry.value) or not _is_real(entry.sigma):
            raise ExtensionError(
                f"{where}: observed() gave column {entry.column.label!r} the value "
                f"{entry.value!r} and sigma {entry.sigma!r}; both must be real numbers"
            )
    chosen = tuple(entry for entry in given if entry.column.label in mask)
    for entry in chosen:
        label = entry.column.label
        why = f" ({entry.note})" if entry.note else ""
        if not math.isfinite(entry.value):
            raise _Refusal(
                f"{path}.mask: column {label!r} of statistic {statistic.name!r} has no target "
                f"value (it is {entry.value!r}){why}"
            )
        if not math.isfinite(entry.sigma) or entry.sigma < 0:
            raise _Refusal(
                f"{path}.mask: column {label!r} of statistic {statistic.name!r} has the sigma "
                f"{entry.sigma!r} from error model {use.name!r}, not a finite non-negative "
                f"number{why}"
            )
        try:
            canonical_json(dict(entry.provenance))
        except (TypeError, ValueError):
            raise ExtensionError(
                f"{where}: observed() gave column {label!r} a provenance that is not canonical "
                "JSON-able data"
            ) from None
    return chosen, tuple(str(note) for note in getattr(observed, "notes", ()))


def _parse_statistic(
    raw: Any, index: int, spec: CalibrationSpec, source: Path, seen: set[str]
) -> FitStatistic:
    """Validate one ``statistics`` entry."""
    path = f"statistics[{index}]"
    raw = _mapping(raw, path)
    _check_keys(raw, path, STATISTIC_KEYS)
    statistic = _find_statistic(raw["name"], f"{path}.name", spec)
    if statistic.name in seen:
        raise _Refusal(f"{path}.name: {statistic.name!r} is repeated")
    seen.add(statistic.name)
    weight = _number(raw["weight"], f"{path}.weight")
    if weight <= 0:
        raise _Refusal(f"{path}.weight: must be positive, found {weight!r}")
    sigma_disc = _number(raw["sigma_disc"], f"{path}.sigma_disc")
    if sigma_disc < 0:
        raise _Refusal(f"{path}.sigma_disc: must not be negative, found {sigma_disc!r}")
    columns_of_target = _parsed_target(statistic, spec, source, path)
    use = _parse_error_model(
        raw["error_model"], f"{path}.error_model", statistic, spec, source, columns_of_target
    )
    columns = target_columns(statistic)
    mask = _parse_mask(raw["mask"], f"{path}.mask", columns)
    observed, notes = _observe(statistic, use, columns, mask, path, spec, source)
    return FitStatistic(statistic.name, weight, sigma_disc, use, mask, observed, notes)


def _sha256(path: Path) -> str:
    """The SHA-256 of a file's bytes."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _identity_document(
    name: str, statistics: tuple[FitStatistic, ...], cut: float, spec: CalibrationSpec
) -> dict[str, Any]:
    """The document the fit-definition identity hashes (see the module docstring)."""
    registry = spec.registry
    extension_hashes = dict(spec.extension_hashes)
    files: dict[str, str] = {}
    code = {label: _sha256(path) for label, path in CODE_FILES.items()}
    for fit in statistics:
        statistic = next(s for s in spec.statistics if s.name == fit.name)
        files.update(dict(statistic.target.files))
        used = [(TARGET_KIND, statistic.target_kind), (ERROR_MODEL, fit.error_model.name)]
        used += list(statistic.target.components)
        for type_, component in used:
            origin = registry.entry(type_, component).source
            if origin in extension_hashes:
                code[origin] = extension_hashes[origin]
    return {
        "definition": {
            "name": name,
            "implausibility_cut": cut,
            "statistics": [
                {
                    "name": fit.name,
                    "weight": fit.weight,
                    "sigma_disc": fit.sigma_disc,
                    "error_model": fit.error_model.provenance,
                    "mask": list(fit.mask),
                }
                for fit in statistics
            ],
        },
        "observed": {
            fit.name: [
                {
                    "label": entry.column.label,
                    "value": entry.value,
                    "sigma": entry.sigma,
                    "provenance": dict(entry.provenance),
                }
                for entry in fit.observed
            ]
            for fit in statistics
        },
        "files": dict(sorted(files.items())),
        "code": dict(sorted(code.items())),
    }


def _parse(raw: Any, source: Path, spec: CalibrationSpec) -> FitDefinition:
    """Validate a parsed fit definition against ``spec``."""
    raw = _mapping(raw, "the fit definition")
    _check_keys(raw, "", TOP_LEVEL_KEYS)
    name = _one_line(raw["name"], "name")
    seen: set[str] = set()
    statistics = tuple(
        _parse_statistic(entry, index, spec, source, seen)
        for index, entry in enumerate(_list(raw["statistics"], "statistics"))
    )
    cut = _number(raw["implausibility_cut"], "implausibility_cut")
    if cut <= 0:
        raise _Refusal(f"implausibility_cut: must be positive, found {cut!r}")
    document = _identity_document(name, statistics, cut, spec)
    identity = hashlib.sha256(canonical_json(document).encode("utf-8")).hexdigest()
    return FitDefinition(source, name, statistics, cut, identity, document, spec)
