"""Build a calibration spec's design: the table of runs a design set holds.

:func:`sobol_design` draws a design set of a calibration spec (:mod:`mimic_bench.calibration_spec`)
as a scrambled Sobol sequence over the searched parameters, ``log10 SubSteps`` when SubSteps is a
range, and the inert control (with no SubSteps column when the spec has no ``substeps``, which
holds it at the template's value); :func:`sobol_design_text` writes its CSV and
:func:`parse_sobol_design` reads one back, so a stored design can be compared with the rebuilt one
(:func:`same_design`). :func:`proposed_design` builds a *proposed* set in the same columns from
given unit points (new runs placed by an analysis rather than a Sobol draw), mapped exactly as a
Sobol point is (:func:`proposed_cells`); :mod:`mimic_bench.store` stores and verifies it.

Design mappings. How a unit coordinate becomes a value is versioned, and each design records its
mapping (:attr:`SobolDesign.mapping`); a stored design is rebuilt under its own, so its run keys
never move. Mapping 1 maps a log-scale coordinate with the C library's ``log10`` and ``**``, whose
last bit can differ between platforms, and rounds a drawn SubSteps coordinate mapped over
``[low, high]``, so the two end integers own half a cell. Mapping 2 (:data:`MAPPING_VERSION`, the
one new designs take) maps a log-scale coordinate in ``decimal`` arithmetic at 40 digits, the same
float on every platform, and maps a drawn SubSteps coordinate over ``[low - 0.5, high + 0.5]``, so
every integer owns a full cell. A linear coordinate maps the same under both, and ``u_SubSteps``
is the unit coordinate of the integer run over ``[low, high]`` under both.

Usage:
    design = sobol_design(spec, "design")
    text = sobol_design_text(design)
"""

from __future__ import annotations

import csv
import decimal
import io
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import numpy as np
from mimic_bench.calibration_spec import CalibrationSpec

SOBOL_ID_COLUMN = "row_id"
KEEP_COLUMN = "keep"
SUBSTEPS_COLUMN = "SubSteps"
SUBSTEPS_DRAWN_COLUMN = "u_SubSteps_drawn"
SUBSTEPS_UNIT_COLUMN = "u_SubSteps"

MAPPINGS = (1, 2)
"""The design mapping versions (see the module docstring)."""

MAPPING_VERSION = 2
"""The mapping a new design takes; read at call time, so a test can pin another."""

DECIMAL_CONTEXT = decimal.Context(
    prec=40,
    rounding=decimal.ROUND_HALF_EVEN,
    Emin=decimal.MIN_EMIN,
    Emax=decimal.MAX_EMAX,
    capitals=1,
    clamp=0,
    flags=[],
    traps=[decimal.InvalidOperation, decimal.DivisionByZero, decimal.Overflow],
)
"""The one ``decimal`` context mapping 2 computes in (40 digits, half-even rounding, the widest
exponents, the default traps), so a caller's own context never changes a value."""


class SobolDesignError(ValueError):
    """A calibration design that cannot be built or read, or a stored design that differs from the
    one the spec builds; the message names the file or set."""


@dataclass(frozen=True)
class SobolRow:
    """One row of a calibration design.

    Attributes:
        row_id: ``<set>-<index>`` with a four-digit index counting from zero.
        cells: ``(column, value)`` for every column between ``row_id`` and ``keep``, in column
            order; ``SubSteps`` is an ``int``, every other value a ``float``.
        keep: 1 when the run's raw output is kept after reduction, else 0.
    """

    row_id: str
    cells: tuple[tuple[str, float | int], ...]
    keep: int

    def value(self, column: str) -> float | int:
        """The row's value in one column.

        Raises:
            KeyError: If the row has no such column.
        """
        for name, value in self.cells:
            if name == column:
                return value
        raise KeyError(column)


@dataclass(frozen=True)
class SobolDesign:
    """A calibration design set.

    Attributes:
        set_name: The design set's name (the spec's; a stored file's stem).
        columns: The CSV header, ``row_id`` first and ``keep`` last.
        rows: The rows in order.
        mapping: The design mapping its values were computed under, one of :data:`MAPPINGS`
            (1 when absent).
    """

    set_name: str
    columns: tuple[str, ...]
    rows: tuple[SobolRow, ...]
    mapping: int = 1


RESERVED_COLUMNS = (
    SOBOL_ID_COLUMN,
    KEEP_COLUMN,
    SUBSTEPS_COLUMN,
    SUBSTEPS_UNIT_COLUMN,
    SUBSTEPS_DRAWN_COLUMN,
)
"""Column names the design writes itself, which no parameter or inert coordinate may take."""


def sobol_columns(spec: CalibrationSpec) -> list[str]:
    """The calibration design's CSV header for a spec.

    ``row_id``; ``u_<name>`` and ``<name>`` for each searched parameter in metadata order;
    ``u_SubSteps_drawn``, ``u_SubSteps`` and ``SubSteps`` when SubSteps is a range (only
    ``SubSteps`` when it is fixed, and none when the spec has no ``substeps``);
    ``u_<inert>`` and ``<inert>``; ``keep``.

    Raises:
        SobolDesignError: If a searched parameter or the inert coordinate is named as one of
            :data:`RESERVED_COLUMNS`, or two columns would have the same name (for example an
            inert ``u_X`` beside a searched ``X``), so no design is written that
            :func:`parse_sobol_design` would refuse.
    """
    names = [parameter.name for parameter in spec.parameters.searched]
    names.append(spec.inert_control.name)
    reserved = [name for name in names if name in RESERVED_COLUMNS]
    if reserved:
        raise SobolDesignError(
            f"{spec.source}: {reserved} would name a column the design writes itself "
            f"({', '.join(RESERVED_COLUMNS)})"
        )
    columns = [SOBOL_ID_COLUMN]
    for parameter in spec.parameters.searched:
        columns += [f"u_{parameter.name}", parameter.name]
    # Without substeps, SubSteps is held at the template's value and has no column.
    if spec.substeps is not None and spec.substeps.range is not None:
        columns += [SUBSTEPS_DRAWN_COLUMN, SUBSTEPS_UNIT_COLUMN, SUBSTEPS_COLUMN]
    elif spec.substeps is not None:
        columns.append(SUBSTEPS_COLUMN)
    inert = spec.inert_control.name
    columns += [f"u_{inert}", inert, KEEP_COLUMN]
    repeated = sorted({column for column in columns if columns.count(column) > 1})
    if repeated:
        raise SobolDesignError(
            f"{spec.source}: the design would have column(s) {repeated} twice; rename the inert "
            "coordinate"
        )
    return columns


def _from_unit(unit: float, bounds: tuple[float, float], scale: str) -> float:
    """Map a unit-interval value to ``bounds``, linearly in the scale (log10 for ``log``)."""
    low, high = bounds
    if scale == "log":
        log_low, log_high = math.log10(low), math.log10(high)
        return float(10.0 ** (log_low + unit * (log_high - log_low)))
    return float(low + unit * (high - low))


def resolve_mapping(mapping: int | None) -> int:
    """``mapping``, or :data:`MAPPING_VERSION` when None.

    Raises:
        SobolDesignError: If the mapping is not one of :data:`MAPPINGS` as an ``int`` (a
            ``bool`` or ``2.0`` is refused), naming ``mapping``.
    """
    mapping = MAPPING_VERSION if mapping is None else mapping
    if isinstance(mapping, bool) or not isinstance(mapping, int) or mapping not in MAPPINGS:
        raise SobolDesignError(f"design mapping {mapping!r} is not one of {list(MAPPINGS)}")
    return mapping


def _log10(value: float | decimal.Decimal) -> decimal.Decimal:
    """``log10`` of a value in ``decimal`` arithmetic (the caller sets :data:`DECIMAL_CONTEXT`)."""
    return decimal.Decimal(value).log10()


def _value_of(unit: float, bounds: tuple[float, float], scale: str, mapping: int) -> float:
    """Map a unit coordinate to ``bounds`` under a design mapping: :func:`_from_unit` under
    mapping 1 and for a linear scale; under mapping 2 a log-scale value is
    ``10 ** (log10 low + u (log10 high - log10 low))`` in ``decimal`` arithmetic."""
    if mapping == 1 or scale != "log":
        return _from_unit(unit, bounds, scale)
    with decimal.localcontext(DECIMAL_CONTEXT):
        low, high = (_log10(bound) for bound in bounds)
        return float(decimal.Decimal(10) ** (low + decimal.Decimal(unit) * (high - low)))


def _substeps_cells(
    drawn: float, low: int, high: int, mapping: int
) -> list[tuple[str, float | int]]:
    """The three SubSteps cells of a drawn coordinate: the drawn point, ``u_SubSteps`` (the unit
    coordinate of the integer run over ``[low, high]``) and the integer SubSteps.

    Mapping 1 rounds ``10 ** (log10 low + u (log10 high - log10 low))`` half up and clips it to
    ``[low, high]``, in float arithmetic. Mapping 2 maps ``u`` over ``[low - 0.5, high + 0.5]`` the
    same way in ``decimal`` arithmetic, takes ``floor(v + 0.5)`` there and clips it to
    ``[low, high]``, so ``u = 0`` gives ``low``, ``u = 1`` gives ``high`` and each integer owns a
    full cell; its ``u_SubSteps`` is computed in ``decimal`` too.
    """
    if mapping == 1:
        value = math.floor(_from_unit(drawn, (float(low), float(high)), "log") + 0.5)
        value = min(max(value, low), high)
        run_unit = (math.log10(value) - math.log10(low)) / (math.log10(high) - math.log10(low))
    else:
        half = decimal.Decimal("0.5")
        with decimal.localcontext(DECIMAL_CONTEXT):
            start, end = _log10(low - half), _log10(high + half)
            mapped = decimal.Decimal(10) ** (start + decimal.Decimal(drawn) * (end - start))
            value = int((mapped + half).to_integral_value(rounding=decimal.ROUND_FLOOR))
            value = min(max(value, low), high)
            run_unit = (_log10(value) - _log10(low)) / (_log10(high) - _log10(low))
    return [
        (SUBSTEPS_DRAWN_COLUMN, drawn),
        (SUBSTEPS_UNIT_COLUMN, float(run_unit)),
        (SUBSTEPS_COLUMN, int(value)),
    ]


def substeps_drawn_unit(low: int, high: int, value: int, mapping: int) -> float:
    """The drawn SubSteps coordinate that maps back to ``value`` under a design mapping: under
    mapping 1 the unit coordinate of ``value`` over ``[low, high]`` (``u_SubSteps``'s formula),
    under mapping 2 its position over ``[low - 0.5, high + 0.5]``, both log10.

    Raises:
        SobolDesignError: If ``mapping`` is not one of :data:`MAPPINGS`.
    """
    if resolve_mapping(mapping) == 1:
        return (math.log10(value) - math.log10(low)) / (math.log10(high) - math.log10(low))
    half = decimal.Decimal("0.5")
    with decimal.localcontext(DECIMAL_CONTEXT):
        start, end = _log10(low - half), _log10(high + half)
        return float((_log10(value) - start) / (end - start))


def _set_index(spec: CalibrationSpec, set_name: str) -> int:
    """The position of a design set in the spec, refusing an unknown name."""
    names = [entry.name for entry in spec.design.sets]
    if set_name not in names:
        raise SobolDesignError(
            f"{spec.source}: design set {set_name!r} is not one of the spec's sets {names}"
        )
    return names.index(set_name)


def sobol_seed(spec: CalibrationSpec, set_name: str) -> int:
    """The seed of a design set: the spec's ``design.seed`` plus the set's index in the spec."""
    return spec.design.seed + _set_index(spec, set_name)


def sobol_design(spec: CalibrationSpec, set_name: str, mapping: int | None = None) -> SobolDesign:
    """Build one design set of a calibration spec: a scrambled Sobol sequence.

    The dimensions are the searched parameters in metadata order, then ``log10 SubSteps`` when
    SubSteps is a range, then the inert control. A fixed SubSteps is a constant column; a spec
    without ``substeps`` has no SubSteps column (the run files keep the template's value).
    ``scipy.stats.qmc.Sobol(d, scramble=True, rng=seed)``, with seed :func:`sobol_seed`, draws
    ``random_base2(m)`` for the smallest ``m`` with ``2**m >= size``, and the first ``size``
    points are kept, so no balance warning is raised.
    A unit coordinate is mapped to its range linearly in the parameter's scale, under the design
    mapping (see the module docstring). A drawn SubSteps coordinate is rounded to an integer in
    the range as the mapping says; ``u_SubSteps`` is the unit coordinate of that integer, the
    value actually run, and ``u_SubSteps_drawn`` the drawn point. Every ``keep`` is 0.

    Args:
        spec: The loaded calibration spec.
        set_name: One of the spec's design sets.
        mapping: The design mapping, one of :data:`MAPPINGS`; :data:`MAPPING_VERSION` when None.

    Returns:
        The design set, deterministic in the spec, the set's name and the mapping.

    Raises:
        SobolDesignError: If the set is not one of the spec's, a column name collides
            (:func:`sobol_columns`), or the mapping is not one of :data:`MAPPINGS`.
    """
    from scipy.stats import qmc

    mapping = resolve_mapping(mapping)
    index = _set_index(spec, set_name)
    columns = tuple(sobol_columns(spec))
    size = spec.design.sets[index].size
    searched = spec.parameters.searched
    substeps = spec.substeps
    drawn_substeps = substeps is not None and substeps.range is not None
    dimensions = len(searched) + (1 if drawn_substeps else 0) + 1
    m = 0
    while 2**m < size:
        m += 1
    sampler = qmc.Sobol(d=dimensions, scramble=True, rng=spec.design.seed + index)
    points = sampler.random_base2(m)[:size]
    inert = spec.inert_control
    rows = []
    for number, point in enumerate(points):
        units = [float(u) for u in point]
        cells: list[tuple[str, float | int]] = []
        for parameter, unit in zip(searched, units, strict=False):
            cells += [
                (f"u_{parameter.name}", unit),
                (parameter.name, _value_of(unit, parameter.range, parameter.scale, mapping)),
            ]
        if drawn_substeps:
            cells += _substeps_cells(units[len(searched)], *substeps.range, mapping)
        elif substeps is not None:
            cells.append((SUBSTEPS_COLUMN, int(substeps.fixed)))
        unit = units[-1]
        cells += [
            (f"u_{inert.name}", unit),
            (inert.name, _value_of(unit, inert.range, inert.scale, mapping)),
        ]
        rows.append(SobolRow(f"{set_name}-{number:04d}", tuple(cells), 0))
    return SobolDesign(set_name, columns, tuple(rows), mapping)


def spec_set_names(spec: CalibrationSpec) -> tuple[str, ...]:
    """The names of the spec's own (Sobol) design sets, in spec order."""
    return tuple(entry.name for entry in spec.design.sets)


def refuse_spec_set_name(spec: CalibrationSpec, set_name: str) -> None:
    """Refuse a proposed set name that is a spec set's, or differs from one only in case.

    A case-insensitive filesystem (macOS's default) would give a proposed ``Test`` and the spec
    set ``test`` one file, so a name whose casefold equals a spec set's is refused as the spec
    set's own name is.

    Raises:
        SobolDesignError: Naming the spec set.
    """
    names = spec_set_names(spec)
    for name in names:
        if name == set_name:
            raise SobolDesignError(
                f"{spec.source}: {set_name!r} is one of the spec's design sets {list(names)}; a "
                "proposed set needs a name of its own"
            )
        if name.casefold() == set_name.casefold():
            raise SobolDesignError(
                f"{spec.source}: proposed set name {set_name!r} differs only in case from the "
                f"spec's design set {name!r}; a case-insensitive filesystem would give both one "
                "file, so it is refused"
            )


def proposed_dimension(spec: CalibrationSpec) -> int:
    """The dimension of a proposed design's unit points: one coordinate per searched parameter,
    plus the drawn SubSteps coordinate when SubSteps is a range (the inert control is drawn)."""
    drawn_substeps = spec.substeps is not None and spec.substeps.range is not None
    return len(spec.parameters.searched) + (1 if drawn_substeps else 0)


def proposed_cells(
    spec: CalibrationSpec, units: Sequence[float], inert_unit: float, mapping: int | None = None
) -> tuple[tuple[str, float | int], ...]:
    """One proposed row's cells (every column between ``row_id`` and ``keep``) from its unit point.

    The mapping is :func:`sobol_design`'s under the same design mapping, coordinate for
    coordinate: a searched parameter's unit value maps to its range linearly in its scale; a drawn
    SubSteps coordinate is rounded to an integer in the range, with ``u_SubSteps`` the unit
    coordinate of that integer; a fixed SubSteps is its constant; the inert control's unit value
    maps to its range in its scale. :func:`mimic_bench.store_designs.stored_design` recomputes a
    stored proposed row through this function, under the set's recorded mapping.

    Args:
        spec: The loaded calibration spec.
        units: The searched parameters' unit coordinates in metadata order, then the drawn
            SubSteps coordinate when SubSteps is a range (:func:`proposed_dimension` values).
        inert_unit: The inert control's unit coordinate.
        mapping: The design mapping, one of :data:`MAPPINGS`; :data:`MAPPING_VERSION` when None.

    Raises:
        SobolDesignError: If ``units`` does not hold :func:`proposed_dimension` coordinates, or the
            mapping is not one of :data:`MAPPINGS`.
    """
    mapping = resolve_mapping(mapping)
    dimension = proposed_dimension(spec)
    if len(units) != dimension:
        raise SobolDesignError(
            f"{spec.source}: a proposed row has {len(units)} unit coordinate(s), the spec's varied "
            f"inputs need {dimension}"
        )
    searched = spec.parameters.searched
    substeps = spec.substeps
    cells: list[tuple[str, float | int]] = []
    for parameter, unit in zip(searched, units[: len(searched)], strict=True):
        cells += [
            (f"u_{parameter.name}", float(unit)),
            (parameter.name, _value_of(float(unit), parameter.range, parameter.scale, mapping)),
        ]
    if substeps is not None and substeps.range is not None:
        cells += _substeps_cells(float(units[len(searched)]), *substeps.range, mapping)
    elif substeps is not None:
        cells.append((SUBSTEPS_COLUMN, int(substeps.fixed)))
    inert = spec.inert_control
    cells += [
        (f"u_{inert.name}", float(inert_unit)),
        (inert.name, _value_of(float(inert_unit), inert.range, inert.scale, mapping)),
    ]
    return tuple(cells)


def proposed_design(
    spec: CalibrationSpec,
    set_name: str,
    unit_points: Sequence[Sequence[float]],
    seed: int,
    mapping: int | None = None,
) -> SobolDesign:
    """Build a proposed design set: rows at given points rather than a Sobol draw.

    The set has :func:`sobol_columns`'s columns and row ids ``<set>-NNNN`` (counting from zero),
    and each point is mapped to values exactly as :func:`sobol_design` maps a Sobol point
    (:func:`proposed_cells`). A point holds the unit coordinates of the varied inputs other than
    the inert control, in :func:`mimic_bench.training.input_names` order: the searched parameters,
    then, when SubSteps is a range, the *drawn* SubSteps coordinate (``u_SubSteps_drawn``), which
    is rounded to an integer SubSteps as there. A caller that must run one integer SubSteps
    exactly passes :func:`substeps_drawn_unit` of that integer under the design's mapping as the
    drawn coordinate, which maps back to the same integer. The inert control's unit coordinate of
    row i is the i-th value of ``numpy.random.Generator(numpy.random.PCG64(seed)).random(n)``,
    uniform on [0, 1); the caller records ``seed`` (in the provenance
    :func:`mimic_bench.store_designs.store_proposed_design` stores). Every ``keep`` is 0.

    Args:
        spec: The loaded calibration spec.
        set_name: The proposed set's name, which must not be one of the spec's sets, nor differ
            from one only in case.
        unit_points: One point per row, each of :func:`proposed_dimension` finite coordinates in
            [0, 1].
        seed: A non-negative integer seeding the inert control's draw.
        mapping: The design mapping, one of :data:`MAPPINGS`; :data:`MAPPING_VERSION` when None.

    Returns:
        The design set, deterministic in its arguments and the spec.

    Raises:
        SobolDesignError: If ``set_name`` is one of the spec's sets or differs from one only in
            case (:func:`refuse_spec_set_name`), there are no points, a point has the wrong
            dimension or a coordinate outside the unit cube (or not finite), the seed is not a
            non-negative integer, a column name collides (:func:`sobol_columns`), or the mapping
            is not one of :data:`MAPPINGS`.
    """
    mapping = resolve_mapping(mapping)
    refuse_spec_set_name(spec, set_name)
    if isinstance(seed, bool) or not isinstance(seed, (int, np.integer)) or seed < 0:
        raise SobolDesignError(
            f"proposed set {set_name!r}: seed {seed!r} is not a non-negative integer"
        )
    columns = tuple(sobol_columns(spec))
    dimension = proposed_dimension(spec)
    points = [list(point) for point in unit_points]
    if not points:
        raise SobolDesignError(f"proposed set {set_name!r}: no points given")
    for number, point in enumerate(points):
        if len(point) != dimension:
            raise SobolDesignError(
                f"proposed set {set_name!r}: point {number} has {len(point)} coordinate(s), the "
                f"spec's varied inputs need {dimension}"
            )
        for coordinate in point:
            value = float(coordinate)
            if not 0.0 <= value <= 1.0:  # also refuses NaN
                raise SobolDesignError(
                    f"proposed set {set_name!r}: point {number} has coordinate {value!r} outside "
                    "the unit cube [0, 1]"
                )
    inert_units = np.random.Generator(np.random.PCG64(int(seed))).random(len(points))
    rows = tuple(
        SobolRow(
            f"{set_name}-{number:04d}",
            proposed_cells(spec, [float(c) for c in point], float(inert_units[number]), mapping),
            0,
        )
        for number, point in enumerate(points)
    )
    return SobolDesign(set_name, columns, rows, mapping)


def with_keep(design: SobolDesign, keep: int) -> SobolDesign:
    """The design with ``keep`` 1 on its first ``keep`` rows and 0 on every other row."""
    rows = tuple(
        SobolRow(row.row_id, row.cells, 1 if number < keep else 0)
        for number, row in enumerate(design.rows)
    )
    return SobolDesign(design.set_name, design.columns, rows, design.mapping)


def same_design(left: SobolDesign, right: SobolDesign) -> bool:
    """Whether two designs are equal in every column but ``keep``, exactly (floats bit for bit)."""
    if left.columns != right.columns or len(left.rows) != len(right.rows):
        return False
    return all(
        (a.row_id, a.cells) == (b.row_id, b.cells)
        for a, b in zip(left.rows, right.rows, strict=True)
    )


def sobol_design_text(design: SobolDesign) -> str:
    """The design as CSV text: floats with ``repr``, SubSteps and ``keep`` as integers, ``\\n``
    line endings, so one design always gives the same bytes."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(design.columns)
    for row in design.rows:
        writer.writerow([row.row_id, *(cell_text(value) for _, value in row.cells), str(row.keep)])
    return buffer.getvalue()


def cell_text(value: float | int) -> str:
    """A design value as CSV text: ``repr`` for a float, ``str`` for an integer.

    The one formatter of design cells: :func:`sobol_design_text` writes every cell with it, and
    :mod:`mimic_bench.store` compares cells through it, so that equal text is equal bits.
    """
    return str(value) if isinstance(value, int) else repr(float(value))


def parse_sobol_design(path: Path, mapping: int = 1) -> SobolDesign:
    """Read a calibration design CSV written by :func:`sobol_design_text`.

    The set name is the file's stem. Structure is checked here; whether it is the design the spec
    builds is the caller's comparison (:func:`same_design`). The CSV does not record its mapping:
    the caller passes the one its set records.

    Args:
        path: The CSV file.
        mapping: The design mapping the set records, one of :data:`MAPPINGS`.

    Returns:
        The design.

    Raises:
        SobolDesignError: If the file cannot be read or parsed as CSV, is empty, its header does
            not start with ``row_id`` and end with ``keep`` or repeats a column, a row's width
            differs from the header's, a row id is empty or repeated, ``SubSteps`` is not an
            integer written in ASCII digits, another value is not a finite number, or ``keep`` is
            not 0 or 1, or the mapping is not one of :data:`MAPPINGS`.
    """
    mapping = resolve_mapping(mapping)
    path = Path(path)
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise SobolDesignError(f"{path}: cannot read the design ({exc})") from exc
    try:
        table = list(csv.reader(io.StringIO(text)))
    except csv.Error as exc:
        raise SobolDesignError(f"{path}: not a readable CSV ({exc})") from exc
    if not table:
        raise SobolDesignError(f"{path}: empty")
    header = table[0]
    if (
        len(header) < 3
        or header[0] != SOBOL_ID_COLUMN
        or header[-1] != KEEP_COLUMN
        or len(set(header)) != len(header)
    ):
        raise SobolDesignError(
            f"{path}: the header must start with {SOBOL_ID_COLUMN}, end with {KEEP_COLUMN} and "
            f"name each column once, found {header}"
        )
    rows = []
    seen: set[str] = set()
    for number, line in enumerate(table[1:], start=2):
        where = f"{path}:{number}"
        if len(line) != len(header):
            raise SobolDesignError(f"{where}: {len(line)} cells, the header has {len(header)}")
        row_id, *cells, keep = line
        if not row_id or row_id in seen:
            raise SobolDesignError(f"{where}: row id {row_id!r} is empty or repeated")
        seen.add(row_id)
        values: list[tuple[str, float | int]] = []
        for column, cell in zip(header[1:-1], cells, strict=True):
            values.append((column, _parse_cell(column, cell, where)))
        if keep not in ("0", "1"):
            raise SobolDesignError(f"{where}: {KEEP_COLUMN} {keep!r} is not 0 or 1")
        rows.append(SobolRow(row_id, tuple(values), int(keep)))
    return SobolDesign(path.stem, tuple(header), tuple(rows), mapping)


def _parse_cell(column: str, cell: str, where: str) -> float | int:
    """Parse one design cell: an integer for ``SubSteps``, a finite float otherwise.

    ``SubSteps`` must be ASCII digits: ``str.isdigit`` alone accepts characters such as ``²``
    that ``int`` then refuses with a bare ``ValueError``.
    """
    if column == SUBSTEPS_COLUMN:
        if not (cell.isascii() and cell.isdigit()):
            raise SobolDesignError(f"{where}: {column} {cell!r} is not a positive integer")
        return int(cell)
    try:
        value = float(cell)
    except ValueError:
        value = math.nan
    if not math.isfinite(value):
        raise SobolDesignError(f"{where}: {column} {cell!r} is not a finite number")
    return value
