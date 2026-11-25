"""Build the design: the table of evaluations a campaign runs.

The design has one row per evaluation, with an identifier (``<set>-<index>``, the index
counting from zero within the set), the set name and one value per design dimension: the real
parameters in spec order, then the inert control. A set is, in order and as the spec asks:

1. one row with every dimension at its default;
2. the corners of the box of the real parameters, the inert control at its default, in binary
   counting order with the first parameter varying slowest and ``low`` before ``high``;
3. Latin-hypercube points, stratified in each dimension's own scale: each of the n equal
   probability intervals of the unit interval holds exactly one point, which is placed
   uniformly at random inside it and then mapped to the range through the scale.

Each set draws from its own random stream, ``numpy.random.SeedSequence(seed, spawn_key=(k,))``
with k the set's position in :data:`mimic_bench.spec.SET_NAMES`, so the streams are distinct,
depend on nothing but the seed and the set's name, and do not change when another set is
resized. Values are written with ``repr`` so that reading them back gives the same floats, and
the file uses ``\\n`` line endings, so one spec always writes the same bytes.

A design made elsewhere (by another sampler or an optimiser) is read by :func:`parse_design`,
which holds it to the same table: the columns :func:`design_columns` names, unique identifiers
that can name a directory, non-empty free-form set labels, and every value finite and inside its
parameter's ``[low, high]``.

A calibration spec (:mod:`mimic_bench.calibration_spec`) has its own design beside this one:
:func:`sobol_design` draws a scrambled Sobol sequence over the searched parameters, ``log10
SubSteps`` when SubSteps is a range, and the inert control (with no SubSteps column when the spec
has no ``substeps``, which holds it at the template's value), and :func:`parse_sobol_design` reads
its CSV back so a stored design can be compared with the rebuilt one (:func:`same_design`).
:func:`proposed_design` builds a *proposed* set in the same columns from given unit points (new
runs placed by an analysis rather than a Sobol draw), mapped exactly as a Sobol point is
(:func:`proposed_cells`); :mod:`mimic_bench.store` stores and verifies it.

Usage:
    spec = load_spec(Path("specs/example.yaml"))
    write_design(build_design(spec), spec, Path("output/design.csv"))
"""

from __future__ import annotations

import csv
import io
import itertools
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import numpy as np
from mimic_bench.calibration_spec import CalibrationSpec
from mimic_bench.manifest import read_csv_rows
from mimic_bench.spec import SET_NAMES, Parameter, Spec

ID_COLUMN = "id"
SET_COLUMN = "set"

IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
"""What a row identifier may be: it names the run's directory."""


class DesignError(ValueError):
    """A design table that does not fit the spec; the message names the file, line and column."""


@dataclass(frozen=True)
class DesignRow:
    """One evaluation.

    Attributes:
        identifier: ``<set>-<index>``, unique across the design.
        set_name: The design set the row belongs to.
        values: One value per design dimension, in :attr:`Spec.all_parameters` order.
    """

    identifier: str
    set_name: str
    values: tuple[float, ...]


def design_columns(spec: Spec) -> list[str]:
    """Return the design table's column names: identifier, set, then every dimension."""
    return [ID_COLUMN, SET_COLUMN, *(parameter.name for parameter in spec.all_parameters)]


def set_rng(seed: int, set_name: str) -> np.random.Generator:
    """Return the random stream of one design set.

    Args:
        seed: The spec's design seed.
        set_name: One of :data:`mimic_bench.spec.SET_NAMES`.

    Returns:
        A generator that depends only on the seed and the set's position in ``SET_NAMES``.
    """
    sequence = np.random.SeedSequence(entropy=seed, spawn_key=(SET_NAMES.index(set_name),))
    return np.random.Generator(np.random.PCG64(sequence))


def latin_hypercube(
    n: int, parameters: Sequence[Parameter], rng: np.random.Generator
) -> np.ndarray:
    """Draw a Latin-hypercube sample, stratified in each parameter's own scale.

    For each dimension in turn the n intervals are assigned to the n points by a random
    permutation and each point is placed uniformly inside its interval, then mapped to the
    range through the parameter's scale. A value that rounds onto a bound is moved to the
    nearest representable value inside it, so every value lies strictly inside its range.

    Args:
        n: Number of points.
        parameters: The dimensions, in column order.
        rng: The random stream to draw from.

    Returns:
        An array of shape ``(n, len(parameters))``.
    """
    unit = np.empty((n, len(parameters)))
    for j in range(len(parameters)):
        unit[:, j] = (rng.permutation(n) + rng.random(n)) / n
    points = np.empty_like(unit)
    for j, parameter in enumerate(parameters):
        inside_low = np.nextafter(parameter.low, np.inf)
        inside_high = np.nextafter(parameter.high, -np.inf)
        points[:, j] = np.clip(parameter.from_unit(unit[:, j]), inside_low, inside_high)
    return points


def corners(spec: Spec) -> np.ndarray:
    """Return the corners of the real parameters' box, the inert control at its default.

    Args:
        spec: The campaign spec.

    Returns:
        An array of shape ``(2 ** len(spec.parameters), len(spec.all_parameters))``.
    """
    default = spec.inert_control.default
    bounds = [(parameter.low, parameter.high) for parameter in spec.parameters]
    return np.array([[*corner, default] for corner in itertools.product(*bounds)], dtype=float)


def build_design(spec: Spec) -> list[DesignRow]:
    """Build every row of the design, set by set in the order pilot, train, holdout.

    Args:
        spec: The campaign spec.

    Returns:
        The rows, each identified ``<set>-<index>`` with a four-digit index.
    """
    dimensions = spec.all_parameters
    rows: list[DesignRow] = []
    for set_name in SET_NAMES:
        entry = spec.design.sets[set_name]
        blocks = []
        if entry.include_defaults:
            blocks.append(np.array([[parameter.default for parameter in dimensions]]))
        if entry.include_corners:
            blocks.append(corners(spec))
        rng = set_rng(spec.design.seed, set_name)
        blocks.append(latin_hypercube(entry.latin_hypercube, dimensions, rng))
        for index, values in enumerate(np.vstack(blocks)):
            rows.append(
                DesignRow(f"{set_name}-{index:04d}", set_name, tuple(float(v) for v in values))
            )
    return rows


def write_design(rows: Sequence[DesignRow], spec: Spec, path: Path) -> None:
    """Write the design table as CSV, creating the parent directory if needed.

    Values are written with ``repr`` so that reading them back gives the same floats, and lines
    end in ``\\n``, so the same rows always write the same bytes. An existing file is replaced.

    Args:
        rows: The design rows.
        spec: The spec the rows were built from, which names the columns.
        path: The file to write.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(design_columns(spec))
        for row in rows:
            writer.writerow([row.identifier, row.set_name, *(repr(v) for v in row.values)])


def parse_design(data: bytes, path: Path, spec: Spec) -> list[DesignRow]:
    """Parse a design table and check it against the spec.

    Args:
        data: The CSV file's bytes.
        path: The file, named in messages.
        spec: The spec whose parameters name the columns and bound the values.

    Returns:
        The rows in file order.

    Raises:
        DesignError: If the columns are not exactly :func:`design_columns`, a line is blank or of
            the wrong width, an identifier is empty, repeats or cannot name a directory, a set
            label is empty, or a value is not a finite number inside its parameter's range.
    """
    try:
        table = read_csv_rows(data, path, design_columns(spec))
    except ValueError as exc:
        raise DesignError(str(exc)) from exc
    rows = []
    for number, (identifier, set_name, *cells) in enumerate(table[1:], start=2):
        where = f"{path}:{number}"
        if not IDENTIFIER.fullmatch(identifier):
            raise DesignError(f"{where}: id {identifier!r} must match {IDENTIFIER.pattern}")
        if not set_name.strip():
            raise DesignError(f"{where}: empty set label")
        values = []
        for parameter, cell in zip(spec.all_parameters, cells, strict=True):
            try:
                value = float(cell)
            except ValueError:
                value = math.nan
            if not parameter.low <= value <= parameter.high:
                raise DesignError(
                    f"{where}: {parameter.name} {cell!r} is not a number in "
                    f"[{parameter.low!r}, {parameter.high!r}]"
                )
            values.append(value)
        rows.append(DesignRow(identifier, set_name, tuple(values)))
    return rows


# The calibration design: a scrambled Sobol sequence over a calibration spec's searched
# parameters, log10 SubSteps when it is a range, and the inert control. It leaves everything above,
# which takes the history-matching spec, exactly as it is.

SOBOL_ID_COLUMN = "row_id"
KEEP_COLUMN = "keep"
SUBSTEPS_COLUMN = "SubSteps"
SUBSTEPS_DRAWN_COLUMN = "u_SubSteps_drawn"
SUBSTEPS_UNIT_COLUMN = "u_SubSteps"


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
    """

    set_name: str
    columns: tuple[str, ...]
    rows: tuple[SobolRow, ...]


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


def sobol_design(spec: CalibrationSpec, set_name: str) -> SobolDesign:
    """Build one design set of a calibration spec: a scrambled Sobol sequence.

    The dimensions are the searched parameters in metadata order, then ``log10 SubSteps`` when
    SubSteps is a range, then the inert control. A fixed SubSteps is a constant column; a spec
    without ``substeps`` has no SubSteps column (the run files keep the template's value).
    ``scipy.stats.qmc.Sobol(d, scramble=True, rng=seed)``, with seed :func:`sobol_seed`, draws
    ``random_base2(m)`` for the smallest ``m`` with ``2**m >= size``, and the first ``size``
    points are kept, so no balance warning is raised.
    A unit coordinate is mapped to its range linearly in the parameter's scale. A drawn SubSteps
    coordinate maps to ``10**(log10 low + u (log10 high - log10 low))``, rounded to the nearest
    integer (half up); ``u_SubSteps`` is the unit coordinate of that integer, the value actually
    run, and ``u_SubSteps_drawn`` the drawn point. Every ``keep`` is 0.

    Args:
        spec: The loaded calibration spec.
        set_name: One of the spec's design sets.

    Returns:
        The design set, deterministic in the spec and the set's name.

    Raises:
        SobolDesignError: If the set is not one of the spec's, or a column name collides
            (:func:`sobol_columns`).
    """
    from scipy.stats import qmc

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
                (parameter.name, _from_unit(unit, parameter.range, parameter.scale)),
            ]
        if drawn_substeps:
            drawn = units[len(searched)]
            low, high = substeps.range
            value = math.floor(_from_unit(drawn, (float(low), float(high)), "log") + 0.5)
            value = min(max(value, low), high)
            run_unit = (math.log10(value) - math.log10(low)) / (math.log10(high) - math.log10(low))
            cells += [
                (SUBSTEPS_DRAWN_COLUMN, drawn),
                (SUBSTEPS_UNIT_COLUMN, float(run_unit)),
                (SUBSTEPS_COLUMN, int(value)),
            ]
        elif substeps is not None:
            cells.append((SUBSTEPS_COLUMN, int(substeps.fixed)))
        unit = units[-1]
        cells += [
            (f"u_{inert.name}", unit),
            (inert.name, _from_unit(unit, inert.range, inert.scale)),
        ]
        rows.append(SobolRow(f"{set_name}-{number:04d}", tuple(cells), 0))
    return SobolDesign(set_name, columns, tuple(rows))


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
    spec: CalibrationSpec, units: Sequence[float], inert_unit: float
) -> tuple[tuple[str, float | int], ...]:
    """One proposed row's cells (every column between ``row_id`` and ``keep``) from its unit point.

    The mapping is :func:`sobol_design`'s, coordinate for coordinate: a searched parameter's unit
    value maps to its range linearly in its scale; a drawn SubSteps coordinate maps to
    ``10**(log10 low + u (log10 high - log10 low))``, rounded to the nearest integer (half up) and
    clipped to the range, with ``u_SubSteps`` the unit coordinate of that integer; a fixed SubSteps
    is its constant; the inert control's unit value maps to its range in its scale.
    :func:`mimic_bench.store.stored_design` recomputes a stored proposed row through this function.

    Args:
        spec: The loaded calibration spec.
        units: The searched parameters' unit coordinates in metadata order, then the drawn
            SubSteps coordinate when SubSteps is a range (:func:`proposed_dimension` values).
        inert_unit: The inert control's unit coordinate.

    Raises:
        SobolDesignError: If ``units`` does not hold :func:`proposed_dimension` coordinates.
    """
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
            (parameter.name, _from_unit(float(unit), parameter.range, parameter.scale)),
        ]
    if substeps is not None and substeps.range is not None:
        drawn = float(units[len(searched)])
        low, high = substeps.range
        value = math.floor(_from_unit(drawn, (float(low), float(high)), "log") + 0.5)
        value = min(max(value, low), high)
        run_unit = (math.log10(value) - math.log10(low)) / (math.log10(high) - math.log10(low))
        cells += [
            (SUBSTEPS_DRAWN_COLUMN, drawn),
            (SUBSTEPS_UNIT_COLUMN, float(run_unit)),
            (SUBSTEPS_COLUMN, int(value)),
        ]
    elif substeps is not None:
        cells.append((SUBSTEPS_COLUMN, int(substeps.fixed)))
    inert = spec.inert_control
    cells += [
        (f"u_{inert.name}", float(inert_unit)),
        (inert.name, _from_unit(float(inert_unit), inert.range, inert.scale)),
    ]
    return tuple(cells)


def proposed_design(
    spec: CalibrationSpec, set_name: str, unit_points: Sequence[Sequence[float]], seed: int
) -> SobolDesign:
    """Build a proposed design set: rows at given points rather than a Sobol draw.

    The set has :func:`sobol_columns`'s columns and row ids ``<set>-NNNN`` (counting from zero),
    and each point is mapped to values exactly as :func:`sobol_design` maps a Sobol point
    (:func:`proposed_cells`). A point holds the unit coordinates of the varied inputs other than
    the inert control, in :func:`mimic_bench.training.input_names` order: the searched parameters,
    then, when SubSteps is a range, the *drawn* SubSteps coordinate (``u_SubSteps_drawn``), which
    is rounded to an integer SubSteps as there. A caller that must run one integer SubSteps
    exactly passes that integer's ``u_SubSteps`` as the drawn coordinate, which maps back to the
    same integer. The inert control's unit coordinate of row i is the i-th value of
    ``numpy.random.Generator(numpy.random.PCG64(seed)).random(n)``, uniform on [0, 1); the caller
    records ``seed`` (in the provenance :func:`mimic_bench.store.store_proposed_design` stores).
    Every ``keep`` is 0.

    Args:
        spec: The loaded calibration spec.
        set_name: The proposed set's name, which must not be one of the spec's sets, nor differ
            from one only in case.
        unit_points: One point per row, each of :func:`proposed_dimension` finite coordinates in
            [0, 1].
        seed: A non-negative integer seeding the inert control's draw.

    Returns:
        The design set, deterministic in its arguments and the spec.

    Raises:
        SobolDesignError: If ``set_name`` is one of the spec's sets or differs from one only in
            case (:func:`refuse_spec_set_name`), there are no points, a point has the wrong
            dimension or a coordinate outside the unit cube (or not finite), the seed is not a
            non-negative integer, or a column name collides (:func:`sobol_columns`).
    """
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
            proposed_cells(spec, [float(c) for c in point], float(inert_units[number])),
            0,
        )
        for number, point in enumerate(points)
    )
    return SobolDesign(set_name, columns, rows)


def with_keep(design: SobolDesign, keep: int) -> SobolDesign:
    """The design with ``keep`` 1 on its first ``keep`` rows and 0 on every other row."""
    rows = tuple(
        SobolRow(row.row_id, row.cells, 1 if number < keep else 0)
        for number, row in enumerate(design.rows)
    )
    return SobolDesign(design.set_name, design.columns, rows)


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


def parse_sobol_design(path: Path) -> SobolDesign:
    """Read a calibration design CSV written by :func:`sobol_design_text`.

    The set name is the file's stem. Structure is checked here; whether it is the design the spec
    builds is the caller's comparison (:func:`same_design`).

    Args:
        path: The CSV file.

    Returns:
        The design.

    Raises:
        SobolDesignError: If the file cannot be read or parsed as CSV, is empty, its header does
            not start with ``row_id`` and end with ``keep`` or repeats a column, a row's width
            differs from the header's, a row id is empty or repeated, ``SubSteps`` is not an
            integer written in ASCII digits, another value is not a finite number, or ``keep`` is
            not 0 or 1.
    """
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
    return SobolDesign(path.stem, tuple(header), tuple(rows))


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
