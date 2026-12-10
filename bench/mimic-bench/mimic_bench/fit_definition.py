"""Load and validate a fit definition: which statistics a calibration fits, and how.

A fit definition names, for one calibration spec, the statistics a fit compares with their targets,
the columns of each it uses (``mask``), how each column's observational error is made
(``error_model``) and how much each statistic counts. Its format, and that of a check definition,
is the manual's (``README.md``, *Fit and check definitions*). A masked column is named by label, by
declared bin centre (matched to :data:`CENTRE_TOLERANCE`, exactly one bin) or by snapshot; every
named column must exist, and none may be named twice. ``sense`` makes a target a limit
(:func:`sided`).

The loader resolves the error model through the spec's registry and decides compatibility from
the components' attributes alone: the statistic's target must ``provide`` every capability the
model ``requires``, and the table scale (the one scale of the table columns the model resolved
through its context's ``column``, which must equal its parsed ``table_scale``) with the statistic's
output scale must be one of its ``scales``. Every component answer is checked against its contract
before use (a breach is an ExtensionError naming the component and its file). A masked column whose
target value is NaN or whose sigma is not finite or is negative is refused, naming the column.

The identity (:attr:`FitDefinition.identity`) is the SHA-256 of the canonical JSON of the loaded
definition (``validation``, ``wave_stop_change`` and ``sense`` only when declared, so a definition
without them keeps its identity), each masked column's observed value, sigma and provenance, the
SHA-256 of each table CSV and sidecar the targets read, and the code: the frozen digests of the fit
rows of :mod:`mimic_bench.code_versions`, with the fit code version above 1, and the SHA-256 of each
extension file that registered a target kind, target function or error model it uses. A check
definition's identity holds the same code mapping.

A check definition (:func:`load_check_definition`) is the same format for held-back statistics
only, judged against a run and never an objective (nothing that scores or searches accepts one).
A statistic whose target kind has the optional ``observed_rows`` capability
(:data:`~mimic_bench.component_contracts.OBSERVED_ROWS`) gives one point per table row matched to a
masked column, every one kept (a masked point whose value or sigma is not finite is refused); one
whose kind lacks it is observed through ``observed``, where a masked column without a value is kept
and reported as having none. Its identity (:attr:`CheckDefinition.identity`) is made as a fit
definition's, over the points (each naming its row) and the columns without a value.

Every refusal raises :class:`FitDefinitionError`, a ``ValueError`` whose message starts with the
fit-definition file and names the dotted key at fault; a component that raises or breaks its
contract raises :class:`~mimic_bench.extensions.ExtensionError`, also starting with the file.
"""

from __future__ import annotations

import hashlib
import math
import numbers
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, NoReturn, Sequence

import numpy as np
import yaml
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
from mimic_bench.code_versions import FIT, code_digests
from mimic_bench.component_contracts import (
    NEEDS_SPEC,
    OBSERVED_ROWS,
    ErrorModelUse,
    ObservedColumn,
    ObservedError,
    TableColumn,
    TargetColumn,
    canonical_json,
    target_columns,
)
from mimic_bench.design import (
    SUBSTEPS_UNIT_COLUMN,
    _substeps_cells,
    resolve_mapping,
    substeps_drawn_unit,
)
from mimic_bench.extensions import COMPONENT_TYPES, ERROR_MODEL, TARGET_KIND, ExtensionError
from mimic_bench.yaml_loading import CoreSchemaLoader, SpecError

TOP_LEVEL_KEYS = ("name", "statistics", "implausibility_cut")
"""A fit definition's required keys."""

OPTIONAL_TOP_LEVEL_KEYS = ("validation", "wave_stop_change")
"""A fit definition's optional keys."""

VALIDATION_KEYS = ("coverage_min", "false_exclusion_max", "sharpness_max", "min_runs")
"""The keys of the ``validation`` block required when it is present."""

OPTIONAL_VALIDATION_KEYS = ("sharpness_min", "substeps_bins")
"""The ``validation`` block's optional keys."""

STATISTIC_KEYS = ("name", "weight", "sigma_disc", "error_model", "mask")
"""The keys of each ``statistics`` entry, all required."""

TWO_SIDED = "two_sided"
SENSES = ("upper", "lower")
"""A statistic's sense when it declares none, and the senses it may declare (:func:`sided`)."""

ONE_SIDED_NOTE = (
    "A statistic with a sense is a limit: its residual is taken from sided(y - z), max(y - z, 0) "
    "for upper (the model must not exceed the target) and min(y - z, 0) for lower, so a column on "
    "the satisfied side or at the target has residual 0 and I 0; a one-sided residual, not a "
    "censored likelihood"
)
"""The sentence appended to a score's, benchmark's or check's rule and to a posterior's likelihood
statement when a statistic has a sense (:func:`sided`)."""

MASK_KEYS = ("columns", "centres", "snapshots")
"""The ways a mask names columns; a mask gives exactly one."""

CENTRE_TOLERANCE = 1e-6
"""A mask centre names the bin whose declared centre it equals to this."""


class FitDefinitionError(ValueError):
    """A fit definition that is malformed or disagrees with the spec it is read against."""


def sided(difference: Any, senses: Any) -> Any:
    """The part of ``difference`` (model minus target) a statistic's sense counts: unchanged for
    :data:`TWO_SIDED`, ``max(difference, 0)`` for ``upper`` (the model must not exceed the target),
    ``min(difference, 0)`` for ``lower``. A NaN difference stays NaN for every sense (a column
    without a model value is unevaluable, never satisfied). ``senses`` is one sense or an array of
    one per column (the last axis of ``difference``); the two-sided result is bit-identical to
    ``difference`` (a clip to infinite bounds)."""
    senses = np.asarray(senses)
    low = np.where(senses == "upper", 0.0, -np.inf)
    high = np.where(senses == "lower", 0.0, np.inf)
    return np.clip(difference, low, high)


@dataclass(frozen=True)
class FitStatistic:
    """One statistic of a fit definition.

    Attributes:
        weight: How much it counts (> 0).
        sigma_disc: The model-discrepancy sigma, in the statistic's output space (>= 0).
        mask: The labels of the columns used, in the statistic's column order.
        observed: Each masked column's target value, sigma and provenance, in that order.
        all_observed: Every column's target value, sigma and provenance as read when the fit was
            loaded, masked or not, in the statistic's column order; not part of the identity.
        sense: :data:`TWO_SIDED`, or ``upper`` or ``lower`` for a limit (:func:`sided`).
    """

    name: str
    weight: float
    sigma_disc: float
    error_model: ErrorModelUse
    mask: tuple[str, ...]
    observed: tuple[ObservedColumn, ...]
    notes: tuple[str, ...]
    all_observed: tuple[ObservedColumn, ...] = ()
    sense: str = TWO_SIDED


@dataclass(frozen=True)
class ValidationBlock:
    """The criterion an emulator's validation must meet (a fit definition's ``validation``).

    Attributes:
        coverage_min: The smallest passing coverage of a fitted group, in (0, 1].
        false_exclusion_max: The largest passing joint false exclusion, in [0, 1].
        sharpness_max: The largest passing sharpness of a masked column, above 0.
        min_runs: The fewest distinct held-out runs a validation may rest on, at least 1.
        sharpness_min: The smallest passing sharpness of a masked column, above 0 and below
            ``sharpness_max``, or None when not declared.
        substeps_bins: The number of bins of equal width in ``u_SubSteps`` the validation is also
            judged in, at least 2, or None when not declared; applied only when the emulator has
            a ``u_SubSteps`` input (:mod:`mimic_bench.validation`).
    """

    coverage_min: float
    false_exclusion_max: float
    sharpness_max: float
    min_runs: int
    sharpness_min: float | None = None
    substeps_bins: int | None = None

    def as_json(self) -> dict[str, float | int]:
        """The block as JSON-able data, keyed as declared (``sharpness_min`` and ``substeps_bins``
        only when declared, so a block without them keeps its identity)."""
        return {
            "coverage_min": self.coverage_min,
            "false_exclusion_max": self.false_exclusion_max,
            "sharpness_max": self.sharpness_max,
            "min_runs": self.min_runs,
            **({} if self.sharpness_min is None else {"sharpness_min": self.sharpness_min}),
            **({} if self.substeps_bins is None else {"substeps_bins": self.substeps_bins}),
        }


@dataclass(frozen=True)
class FitDefinition:
    """A loaded fit definition.

    Attributes:
        statistics: Its statistics, in file order.
        implausibility_cut: The implausibility above which a point is ruled out (> 0).
        identity: The SHA-256 described in the module docstring.
        identity_document: The canonical JSON-able document :attr:`identity` hashes.
        wave_stop_change: The declared wave stopping rule (> 0), or None.
    """

    source: Path
    name: str
    statistics: tuple[FitStatistic, ...]
    implausibility_cut: float
    identity: str
    identity_document: Mapping[str, Any] = field(compare=False, repr=False)
    spec: CalibrationSpec = field(compare=False, repr=False)
    validation: ValidationBlock | None = None
    wave_stop_change: float | None = None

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
    raw = _read_yaml(path, "fit definition")
    try:
        return _parse(raw, path, spec)
    except _Refusal as exc:
        raise FitDefinitionError(f"{path}: {exc}") from exc


def _read_yaml(path: Path, what: str) -> Any:
    """Read ``path`` with the bench's strict YAML loader; ``what`` names the file in a refusal.

    Raises:
        FitDefinitionError: If the file cannot be read or is not valid YAML.
    """
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise FitDefinitionError(f"{path}: cannot read {what} ({exc.strerror})") from exc
    try:
        return yaml.load(data.decode("utf-8"), Loader=CoreSchemaLoader)  # a SafeLoader subclass
    except (UnicodeDecodeError, yaml.YAMLError, SpecError) as exc:
        raise FitDefinitionError(f"{path}: not a valid {what} ({exc})") from exc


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
        self.column_labels = tuple(column.label for column in target_columns(statistic))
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


def _find_statistic(
    raw: Any, path: str, spec: CalibrationSpec, *, check: bool = False
) -> Statistic:
    """The spec statistic ``raw`` names, refusing one without a target, and one held back (for a
    fit) or not held back (for a check, ``check`` True)."""
    name = _text(raw, path)
    statistic = next((s for s in spec.statistics if s.name == name), None)
    if statistic is None:
        names = ", ".join(s.name for s in spec.statistics)
        raise _Refusal(f"{path}: {name!r} is not a statistic of {spec.source} ({names})")
    what = "a check definition" if check else "a fit"
    if statistic.target_kind is None:
        raise _Refusal(f"{path}: statistic {name!r} has no target, so it cannot enter {what}")
    if check:
        if not statistic.held_back:
            raise _Refusal(
                f"{path}: statistic {name!r} is not held back (no held_back: true in "
                f"{spec.source}), so it cannot enter a check definition; a fitted statistic is "
                "judged by its fit definition"
            )
        return statistic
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


def _target_where(statistic: Statistic, spec: CalibrationSpec, source: Path, path: str) -> str:
    """How a refusal names a statistic's target kind: the file, the key, the kind and its file."""
    target_source = spec.registry.entry(TARGET_KIND, statistic.target_kind).source
    return f"{source}: {path}: target kind {statistic.target_kind!r} ({target_source})"


def _check_real(entry: ObservedColumn, where: str, method: str) -> None:
    """Refuse an observed value or sigma that is not a real number (a broken component)."""
    if not _is_real(entry.value) or not _is_real(entry.sigma):
        raise ExtensionError(
            f"{where}: {method} gave column {entry.column.label!r} the value "
            f"{entry.value!r} and sigma {entry.sigma!r}; both must be real numbers"
        )


def _check_point(
    entry: ObservedColumn,
    statistic: Statistic,
    use: ErrorModelUse,
    path: str,
    where: str,
    method: str,
    rows: Any = None,
) -> None:
    """Refuse a masked column's (or, ``rows`` given, one of its matched rows') observed value
    unless its value is finite, its sigma finite and non-negative and its provenance canonical
    JSON-able data."""
    label = entry.column.label
    why = f" ({entry.note})" if entry.note else ""
    at = f"column {label!r}" if rows is None else f"column {label!r} (table rows {rows!r})"
    if not math.isfinite(entry.value):
        raise _Refusal(
            f"{path}.mask: {at} of statistic {statistic.name!r} has no target value (it is "
            f"{entry.value!r}){why}"
        )
    if not math.isfinite(entry.sigma) or entry.sigma < 0:
        raise _Refusal(
            f"{path}.mask: {at} of statistic {statistic.name!r} has the sigma "
            f"{entry.sigma!r} from error model {use.name!r}, not a finite non-negative "
            f"number{why}"
        )
    try:
        canonical_json(dict(entry.provenance))
    except (TypeError, ValueError):
        raise ExtensionError(
            f"{where}: {method} gave column {label!r} a provenance that is not canonical "
            "JSON-able data"
        ) from None


def call_observed(
    spec: CalibrationSpec,
    statistic: Statistic,
    columns: tuple[TargetColumn, ...],
    use: ErrorModelUse,
) -> Any:
    """The statistic's target kind's ``observed``, given the spec when the kind has
    :data:`~mimic_bench.component_contracts.NEEDS_SPEC`."""
    kind = spec.registry.target_kind(statistic.target_kind)
    keywords = {"spec": spec} if getattr(kind, NEEDS_SPEC, False) else {}
    return kind.observed(statistic.target, columns, use, **keywords)


def _observed_columns(
    statistic: Statistic,
    use: ErrorModelUse,
    columns: tuple[TargetColumn, ...],
    spec: CalibrationSpec,
    where: str,
) -> tuple[tuple[ObservedColumn, ...], tuple[str, ...]]:
    """Every column's observed value through the target kind's ``observed``, checked against its
    contract (one ObservedColumn per target column, in order, value and sigma real numbers); with
    the statistic-level notes."""
    observed = _component(where, "observed()", lambda: call_observed(spec, statistic, columns, use))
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
        _check_real(entry, where, "observed()")
    return given, tuple(str(note) for note in getattr(observed, "notes", ()))


def _observe(
    statistic: Statistic,
    use: ErrorModelUse,
    columns: tuple[TargetColumn, ...],
    mask: tuple[str, ...],
    path: str,
    spec: CalibrationSpec,
    source: Path,
) -> tuple[tuple[ObservedColumn, ...], tuple[str, ...], tuple[ObservedColumn, ...]]:
    """The masked columns' observed values, each refused unless its value is finite and its
    sigma finite and non-negative; with the statistic's notes and every column's observed value."""
    where = _target_where(statistic, spec, source, path)
    given, notes = _observed_columns(statistic, use, columns, spec, where)
    chosen = tuple(entry for entry in given if entry.column.label in mask)
    for entry in chosen:
        _check_point(entry, statistic, use, path, where, "observed()")
    return chosen, notes, given


def _parse_statistic(
    raw: Any, index: int, spec: CalibrationSpec, source: Path, seen: set[str]
) -> FitStatistic:
    """Validate one ``statistics`` entry."""
    path = f"statistics[{index}]"
    raw = _mapping(raw, path)
    _check_keys(raw, path, STATISTIC_KEYS, ("sense",))
    sense = raw.get("sense", TWO_SIDED)
    if "sense" in raw and sense not in SENSES:
        raise _Refusal(f"{path}.sense: must be one of {list(SENSES)}, found {sense!r}")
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
    observed, notes, every = _observe(statistic, use, columns, mask, path, spec, source)
    return FitStatistic(
        statistic.name, weight, sigma_disc, use, mask, observed, notes, every, sense
    )


def _files_and_code(
    statistics: Sequence[FitStatistic | CheckStatistic], spec: CalibrationSpec
) -> tuple[dict[str, str], dict[str, str]]:
    """The SHA-256 of each table CSV and sidecar the statistics' targets read, and the code the
    identity depends on (the frozen digests of the fit rows of :mod:`mimic_bench.code_versions`
    and the fit code version above 1, no code file read, and the SHA-256 of each extension file
    that registered a target kind, target function or error model they use), each sorted by
    name."""
    registry = spec.registry
    extension_hashes = dict(spec.extension_hashes)
    files: dict[str, str] = {}
    code = code_digests(FIT)
    for entry in statistics:
        statistic = next(s for s in spec.statistics if s.name == entry.name)
        files.update(dict(statistic.target.files))
        used = [(TARGET_KIND, statistic.target_kind), (ERROR_MODEL, entry.error_model.name)]
        used += list(statistic.target.components)
        for type_, component in used:
            origin = registry.entry(type_, component).source
            if origin in extension_hashes:
                code[origin] = extension_hashes[origin]
    return dict(sorted(files.items())), dict(sorted(code.items()))


def _point_json(entry: ObservedColumn) -> dict[str, Any]:
    """One observed value as the identity document records it."""
    return {
        "label": entry.column.label,
        "value": entry.value,
        "sigma": entry.sigma,
        "provenance": dict(entry.provenance),
    }


def _identity_document(
    name: str,
    statistics: tuple[FitStatistic, ...],
    cut: float,
    spec: CalibrationSpec,
    validation: ValidationBlock | None,
    wave_stop_change: float | None,
) -> dict[str, Any]:
    """The document the fit-definition identity hashes (see the module docstring)."""
    files, code = _files_and_code(statistics, spec)
    definition: dict[str, Any] = {
        "name": name,
        "implausibility_cut": cut,
        "statistics": [
            {
                "name": fit.name,
                "weight": fit.weight,
                "sigma_disc": fit.sigma_disc,
                "error_model": fit.error_model.provenance,
                "mask": list(fit.mask),
                **({} if fit.sense == TWO_SIDED else {"sense": fit.sense}),
            }
            for fit in statistics
        ],
    }
    if validation is not None:
        definition["validation"] = validation.as_json()
    if wave_stop_change is not None:
        definition["wave_stop_change"] = wave_stop_change
    return {
        "definition": definition,
        "observed": {
            fit.name: [_point_json(entry) for entry in fit.observed] for fit in statistics
        },
        "files": files,
        "code": code,
    }


def _empty_substeps_bin(low: int, high: int, bins: int) -> int | None:
    """The first of ``bins`` bins of equal width in ``u_SubSteps`` over [0, 1] (bin k holds
    ``k / bins <= u < (k + 1) / bins``, the last also ``u = 1``) that no integer of ``[low, high]``
    can occupy, its ``u_SubSteps`` as the current design mapping computes it; None when each bin
    can hold one. ``u_SubSteps`` rises with the integer, so a bin is empty when the smallest
    integer at or above its lower edge lies beyond it."""
    mapping = resolve_mapping(None)

    def unit(value: int) -> float:
        drawn = substeps_drawn_unit(low, high, value, mapping)
        return dict(_substeps_cells(drawn, low, high, mapping))[SUBSTEPS_UNIT_COLUMN]

    for k in range(1, bins - 1):  # bin 0 holds low (u = 0) and the last bin high (u = 1)
        first, last = low, high
        while first < last:  # the smallest integer whose u_SubSteps reaches k / bins
            middle = (first + last) // 2
            if unit(middle) >= k / bins:
                last = middle
            else:
                first = middle + 1
        if unit(first) >= (k + 1) / bins:
            return k
    return None


def _parse(raw: Any, source: Path, spec: CalibrationSpec) -> FitDefinition:
    """Validate a parsed fit definition against ``spec``."""
    raw = _mapping(raw, "the fit definition")
    _check_keys(raw, "", TOP_LEVEL_KEYS, OPTIONAL_TOP_LEVEL_KEYS)
    name = _one_line(raw["name"], "name")
    seen: set[str] = set()
    statistics = tuple(
        _parse_statistic(entry, index, spec, source, seen)
        for index, entry in enumerate(_list(raw["statistics"], "statistics"))
    )
    cut = _number(raw["implausibility_cut"], "implausibility_cut")
    if cut <= 0:
        raise _Refusal(f"implausibility_cut: must be positive, found {cut!r}")

    def number(value: Any, path: str) -> float:
        """A finite number; an integer too large for a float is refused, not an OverflowError."""
        try:
            return _number(value, path)
        except OverflowError:
            raise _Refusal(
                f"{path}: expected a finite number, found an integer too large"
            ) from None

    validation = None
    if "validation" in raw:  # every refusal names validation.<key>
        block = _mapping(raw["validation"], "validation")
        _check_keys(block, "validation", VALIDATION_KEYS, OPTIONAL_VALIDATION_KEYS)
        values = {}
        for key, inside, wording in (
            ("coverage_min", lambda v: 0 < v <= 1, "in (0, 1]"),
            ("false_exclusion_max", lambda v: 0 <= v <= 1, "in [0, 1]"),
            ("sharpness_max", lambda v: v > 0, "above 0"),
            (
                "sharpness_min",
                lambda v: 0 < v < values["sharpness_max"],
                "above 0 and below sharpness_max",
            ),
        ):
            if key not in block:
                continue
            value = number(block[key], f"validation.{key}")
            if not inside(value):
                raise _Refusal(f"validation.{key}: must be {wording}, found {value!r}")
            values[key] = value
        min_runs = _integer(block["min_runs"], "validation.min_runs", minimum=1)
        bins = None
        if "substeps_bins" in block:
            bins = _integer(block["substeps_bins"], "validation.substeps_bins", minimum=2)
            bounds = spec.substeps.range if spec.substeps is not None else None
            empty = None if bounds is None else _empty_substeps_bin(*bounds, bins)
            if empty is not None:
                raise _Refusal(
                    f"validation.substeps_bins: {bins} bins of u_SubSteps over the spec's SubSteps "
                    f"range {list(bounds)} leave bin {empty} ([{empty / bins:g}, "
                    f"{(empty + 1) / bins:g})) no integer to run, so it could never pass; declare "
                    "fewer bins"
                )
        validation = ValidationBlock(**values, min_runs=min_runs, substeps_bins=bins)
    wave_stop_change = None
    if "wave_stop_change" in raw:
        wave_stop_change = number(raw["wave_stop_change"], "wave_stop_change")
        if wave_stop_change <= 0:
            raise _Refusal(f"wave_stop_change: must be positive, found {wave_stop_change!r}")
    document = _identity_document(name, statistics, cut, spec, validation, wave_stop_change)
    identity = hashlib.sha256(canonical_json(document).encode("utf-8")).hexdigest()
    return FitDefinition(
        source, name, statistics, cut, identity, document, spec, validation, wave_stop_change
    )


# Check definitions: held-back statistics, never an objective.


@dataclass(frozen=True)
class CheckStatistic:
    """One held-back statistic of a check definition.

    Attributes:
        sigma_disc: The model-discrepancy sigma, in the statistic's output space (>= 0).
        mask: The labels of the columns used, in the statistic's column order.
        points: Every observed point of the masked columns, in column order and, within a column,
            in its matched rows' order: one per matched table row when the target kind has
            ``observed_rows`` (each row its own point, never combined), else one per column
            with an observed value. Each value is finite and each sigma finite and non-negative.
        without_value: The masked columns without an observed value, as the target kind's
            ``observed`` gives them (NaN, with its note): only for a target kind without
            ``observed_rows`` (a column matched to several rows, say). Reported, never compared.
    """

    name: str
    sigma_disc: float
    error_model: ErrorModelUse
    mask: tuple[str, ...]
    points: tuple[ObservedColumn, ...]
    without_value: tuple[ObservedColumn, ...]
    by_rows: bool
    notes: tuple[str, ...]
    sense: str = TWO_SIDED


@dataclass(frozen=True)
class CheckDefinition:
    """A loaded check definition: held-back statistics, judged against a run and never an
    objective (nothing that scores or searches accepts one).

    Attributes:
        statistics: Its statistics, in file order.
        identity: The SHA-256 of :attr:`identity_document`, made as a fit definition's.
    """

    source: Path
    name: str
    statistics: tuple[CheckStatistic, ...]
    identity: str
    identity_document: Mapping[str, Any] = field(compare=False, repr=False)
    spec: CalibrationSpec = field(compare=False, repr=False)

    def statistic(self, name: str) -> CheckStatistic:
        """The check's statistic called ``name``.

        Raises:
            KeyError: If the check has no such statistic.
        """
        for statistic in self.statistics:
            if statistic.name == name:
                return statistic
        raise KeyError(f"check definition {self.name!r} has no statistic {name!r}")


CHECK_TOP_LEVEL_KEYS = ("name", "statistics")
"""A check definition's keys, both required."""

CHECK_STATISTIC_KEYS = ("name", "sigma_disc", "error_model", "mask")
"""The keys of each check ``statistics`` entry, all required."""


def load_check_definition(path: Path, spec: CalibrationSpec) -> CheckDefinition:
    """Read and validate a check definition against a loaded calibration spec.

    Each statistic is read as a fit definition's, with no ``weight`` and no
    ``implausibility_cut`` (each refused by name: a check is never an objective) and every
    statistic held back. Points and identity are as the module docstring states.

    Args:
        path: The check-definition file.
        spec: The calibration spec whose statistics, targets and registry it uses.

    Raises:
        FitDefinitionError: On any refusal; the message starts with ``path`` and names the dotted
            key at fault.
        ExtensionError: If a component raises or breaks its contract; the message starts with
            ``path``.
    """
    path = Path(path)
    raw = _read_yaml(path, "check definition")
    try:
        return _parse_check(raw, path, spec)
    except _Refusal as exc:
        raise FitDefinitionError(f"{path}: {exc}") from exc


def _refuse_objective_key(raw: Mapping[str, Any], path: str, key: str) -> None:
    """Refuse a fit-definition key that makes an objective (``weight``, ``implausibility_cut``)."""
    if key in raw:
        raise _Refusal(
            f"{_join(path, key) if path else key}: a check definition takes no {key}: its "
            "held-back statistics are never an objective (a fit definition carries weights and "
            "the cut)"
        )


def _observe_rows(
    statistic: Statistic,
    use: ErrorModelUse,
    columns: tuple[TargetColumn, ...],
    mask: tuple[str, ...],
    path: str,
    spec: CalibrationSpec,
    source: Path,
) -> tuple[tuple[ObservedColumn, ...], tuple[ObservedColumn, ...], bool, tuple[str, ...]]:
    """A held-back statistic's points, the masked columns without an observed value, whether the
    target kind's ``observed_rows`` served it, and the notes (see :func:`load_check_definition`)."""
    where = _target_where(statistic, spec, source, path)
    target_kind = spec.registry.target_kind(statistic.target_kind)
    method = getattr(target_kind, OBSERVED_ROWS, None)
    if not callable(method):
        given, notes = _observed_columns(statistic, use, columns, spec, where)
        points, without = [], []
        for entry in given:
            if entry.column.label not in mask:
                continue
            if math.isnan(entry.value):
                without.append(entry)
                continue
            _check_point(entry, statistic, use, path, where, "observed()")
            points.append(entry)
        return tuple(points), tuple(without), False, notes
    name = f"{OBSERVED_ROWS}()"
    answer = _component(where, name, lambda: method(statistic.target, columns, use))
    given = getattr(answer, "columns", None)
    if (
        not isinstance(given, tuple)
        or len(given) != len(columns)
        or any(
            not isinstance(entries, tuple)
            or not entries
            or any(
                not isinstance(entry, ObservedColumn) or entry.column != column for entry in entries
            )
            for entries, column in zip(given, columns, strict=True)
        )
    ):
        raise ExtensionError(
            f"{where}: {name} must give, per target column in order, a non-empty tuple of "
            "ObservedColumn of that column"
        )
    points = []
    for entries in given:
        for entry in entries:
            _check_real(entry, where, name)
        if entries[0].column.label not in mask:
            continue
        for entry in entries:
            rows = entry.provenance.get("rows") if isinstance(entry.provenance, Mapping) else None
            _check_point(entry, statistic, use, path, where, name, rows)
            points.append(entry)
    return tuple(points), (), True, tuple(str(note) for note in getattr(answer, "notes", ()))


def _parse_check_statistic(
    raw: Any, index: int, spec: CalibrationSpec, source: Path, seen: set[str]
) -> CheckStatistic:
    """Validate one check ``statistics`` entry."""
    path = f"statistics[{index}]"
    raw = _mapping(raw, path)
    _refuse_objective_key(raw, path, "weight")
    _check_keys(raw, path, CHECK_STATISTIC_KEYS, ("sense",))
    sense = raw.get("sense", TWO_SIDED)
    if "sense" in raw and sense not in SENSES:
        raise _Refusal(f"{path}.sense: must be one of {list(SENSES)}, found {sense!r}")
    statistic = _find_statistic(raw["name"], f"{path}.name", spec, check=True)
    if statistic.name in seen:
        raise _Refusal(f"{path}.name: {statistic.name!r} is repeated")
    seen.add(statistic.name)
    sigma_disc = _number(raw["sigma_disc"], f"{path}.sigma_disc")
    if sigma_disc < 0:
        raise _Refusal(f"{path}.sigma_disc: must not be negative, found {sigma_disc!r}")
    columns_of_target = _parsed_target(statistic, spec, source, path)
    use = _parse_error_model(
        raw["error_model"], f"{path}.error_model", statistic, spec, source, columns_of_target
    )
    columns = target_columns(statistic)
    mask = _parse_mask(raw["mask"], f"{path}.mask", columns)
    points, without, by_rows, notes = _observe_rows(
        statistic, use, columns, mask, path, spec, source
    )
    return CheckStatistic(
        statistic.name, sigma_disc, use, mask, points, without, by_rows, notes, sense
    )


def _check_identity_document(
    name: str, statistics: tuple[CheckStatistic, ...], spec: CalibrationSpec
) -> dict[str, Any]:
    """The document the check-definition identity hashes (see :func:`load_check_definition`)."""
    files, code = _files_and_code(statistics, spec)
    return {
        "definition": {
            "name": name,
            "statistics": [
                {
                    "name": check.name,
                    "sigma_disc": check.sigma_disc,
                    "error_model": check.error_model.provenance,
                    "mask": list(check.mask),
                    **({} if check.sense == TWO_SIDED else {"sense": check.sense}),
                }
                for check in statistics
            ],
        },
        "observed": {
            check.name: [_point_json(entry) for entry in check.points] for check in statistics
        },
        "without_value": {
            check.name: [
                {"label": entry.column.label, "note": entry.note} for entry in check.without_value
            ]
            for check in statistics
        },
        "files": files,
        "code": code,
    }


def _parse_check(raw: Any, source: Path, spec: CalibrationSpec) -> CheckDefinition:
    """Validate a parsed check definition against ``spec``."""
    raw = _mapping(raw, "the check definition")
    _refuse_objective_key(raw, "", "implausibility_cut")
    _check_keys(raw, "", CHECK_TOP_LEVEL_KEYS)
    name = _one_line(raw["name"], "name")
    seen: set[str] = set()
    statistics = tuple(
        _parse_check_statistic(entry, index, spec, source, seen)
        for index, entry in enumerate(_list(raw["statistics"], "statistics"))
    )
    document = _check_identity_document(name, statistics, spec)
    identity = hashlib.sha256(canonical_json(document).encode("utf-8")).hexdigest()
    return CheckDefinition(source, name, statistics, identity, document, spec)
