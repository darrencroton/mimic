"""Reader and conversions for the observational tables held in this directory.

Each table is a CSV with a YAML sidecar of the same stem (see ``README.md`` for the schema and the
h convention). This module reads a table, converts quantities between the table's h and a
simulation's h, and reduces per-galaxy data to binned medians. It applies no conversion inside
:func:`read_table`: a conversion is a call written where the table is used.
"""

import math
from pathlib import Path

import numpy as np
import yaml

NOT_STATED = "not stated"
"""The sidecar value for anything the source does not state."""

SIDECAR_KEYS = (
    "quantity",
    "paper",
    "source",
    "redshift",
    "columns",
    "table_h",
    "imf",
    "errors",
    "checked",
)
"""The sidecar keys, in the order the schema requires."""

COLUMN_KEYS = ("name", "kind", "units", "h_power", "log")
"""The keys of each sidecar column entry, in the order the schema requires."""

CHECKED_PREFIXES = ("yes: ", "not checked: ")
"""A sidecar's ``checked`` value must start with one of these."""


def _is_number(value):
    """Return True for a YAML number that is finite: an int or float, never a bool."""
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _validate_column_entry(entry, index, where):
    """Check one sidecar column entry against the schema; raise ``ValueError`` if it breaks it."""
    if not isinstance(entry, dict) or tuple(entry) != COLUMN_KEYS:
        raise ValueError(
            f"{where}: column entry {index} must have exactly the keys {', '.join(COLUMN_KEYS)} "
            f"in that order"
        )
    h_power, log, kind = entry["h_power"], entry["log"], entry["kind"]
    if kind not in ("number", "label"):
        raise ValueError(f"{where}: column entry {index} has kind {kind!r}, not number or label")
    if not (_is_number(h_power) or h_power == NOT_STATED):
        raise ValueError(f"{where}: column entry {index} h_power must be a number or not stated")
    if not (isinstance(log, bool) or log == NOT_STATED):
        raise ValueError(f"{where}: column entry {index} log must be true, false or not stated")
    if kind == "label" and not (
        entry["units"] == "none"
        and _is_number(h_power)
        and h_power == 0
        and isinstance(log, bool)
        and log is False
    ):
        raise ValueError(
            f"{where}: label column entry {index} must have units none, h_power 0 and log false"
        )


def _validate_sidecar(meta, where):
    """Check a parsed sidecar against the schema; raise ``ValueError`` naming ``where``."""
    if not isinstance(meta, dict):
        raise ValueError(f"{where}: the sidecar must be a mapping")
    missing = [key for key in SIDECAR_KEYS if key not in meta]
    if missing:
        raise ValueError(f"{where}: missing sidecar key(s) {', '.join(missing)}")
    extra = [key for key in meta if key not in SIDECAR_KEYS]
    if extra:
        raise ValueError(
            f"{where}: sidecar key(s) outside the schema: {', '.join(map(str, extra))}"
        )
    if tuple(meta) != SIDECAR_KEYS:
        raise ValueError(f"{where}: sidecar keys are out of the schema's order")
    columns = meta["columns"]
    if not isinstance(columns, list) or not columns:
        raise ValueError(f"{where}: columns must be a non-empty list")
    for index, entry in enumerate(columns):
        _validate_column_entry(entry, index, where)
    table_h = meta["table_h"]
    if not (table_h == NOT_STATED or (_is_number(table_h) and table_h > 0)):
        raise ValueError(f"{where}: table_h must be a number greater than zero or not stated")
    checked = meta["checked"]
    if not (isinstance(checked, str) and checked.startswith(CHECKED_PREFIXES)):
        raise ValueError(f"{where}: checked must start with 'yes: ' or 'not checked: '")


def _read_csv_rows(path):
    """Return ``(header, rows)`` from a table CSV; raise ``ValueError`` on a misplaced comment."""
    header = None
    rows = []
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            if header is not None:
                raise ValueError(f"{path}: line {number}: a comment line after the header")
            continue
        cells = [cell.strip() for cell in line.split(",")]
        if header is None:
            header = cells
        else:
            rows.append((number, cells))
    if header is None:
        raise ValueError(f"{path}: no header row")
    return header, rows


def read_table(stem, directory=None):
    """Read ``<stem>.csv`` and ``<stem>.yaml`` and return ``(columns, meta)``.

    ``directory`` defaults to the directory holding this module. ``columns`` maps each column name
    to a numpy array: float64 for a ``number`` column (an empty cell becomes NaN) and ``str`` for a
    ``label`` column. ``meta`` is the sidecar as a dict. No conversion is applied.

    Raises ``ValueError``, naming the file, for a sidecar that breaks the schema, a header that
    disagrees with the sidecar's columns, a row of the wrong length, or a cell that is not valid
    for its column's kind.
    """
    directory = Path(__file__).resolve().parent if directory is None else Path(directory)
    csv_path = directory / f"{stem}.csv"
    yaml_path = directory / f"{stem}.yaml"

    meta = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    _validate_sidecar(meta, yaml_path)

    header, rows = _read_csv_rows(csv_path)
    if len(set(header)) != len(header):
        raise ValueError(f"{csv_path}: duplicate column names in the header")
    sidecar_names = [entry["name"] for entry in meta["columns"]]
    if header != sidecar_names:
        raise ValueError(
            f"{csv_path}: header {header} differs from the sidecar's columns {sidecar_names} "
            f"({yaml_path.name})"
        )

    cells = {name: [] for name in header}
    for number, row in rows:
        if len(row) != len(header):
            raise ValueError(f"{csv_path}: line {number}: {len(row)} cells, expected {len(header)}")
        for name, cell in zip(header, row, strict=True):
            cells[name].append(cell)

    columns = {}
    for entry in meta["columns"]:
        name = entry["name"]
        if entry["kind"] == "label":
            if any(cell == "" for cell in cells[name]):
                raise ValueError(f"{csv_path}: empty cell in label column {name}")
            columns[name] = np.array(cells[name], dtype=str)
            continue
        values = []
        for cell in cells[name]:
            if cell == "":
                values.append(math.nan)
                continue
            try:
                value = float(cell)
            except ValueError:
                raise ValueError(f"{csv_path}: {cell!r} in column {name} is not a number") from None
            if not math.isfinite(value):
                raise ValueError(f"{csv_path}: {cell!r} in column {name} is not finite")
            values.append(value)
        columns[name] = np.array(values, dtype=np.float64)
    return columns, meta


def _real_scalar(value, name, positive=False):
    """Return ``value`` as a Python float; raise ``ValueError`` naming ``name`` if it is not valid.

    A valid value is a Python or NumPy integer or floating scalar (never a bool), finite, and
    greater than zero when ``positive`` is set.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float, np.integer, np.floating)):
        raise ValueError(f"{name} must be a real scalar (int or float, not bool), got {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} must be finite, got {value!r}")
    if positive and number <= 0.0:
        raise ValueError(f"{name} must be greater than zero, got {value!r}")
    return number


def _log_shift(h_power, h, table_h, imf_shift_dex):
    """Return the dex shift ``h_power * log10(h / table_h) + imf_shift_dex`` on Python floats."""
    h_power = _real_scalar(h_power, "h_power")
    h = _real_scalar(h, "h", positive=True)
    table_h = _real_scalar(table_h, "table_h", positive=True)
    imf_shift_dex = _real_scalar(imf_shift_dex, "imf_shift_dex")
    return h_power * math.log10(h / table_h) + imf_shift_dex


def convert_log_mass(log_m, h_power, h, table_h=1.0, imf_shift_dex=0.0):
    """Convert ``log10`` masses to the simulation's h and IMF.

    Returns ``log_m + h_power * log10(h / table_h) + imf_shift_dex``.

    The h convention: ``h`` is the simulation's Hubble parameter (the run's ``hubble_h``) and
    ``table_h`` the h the table's values assume. A quantity carrying ``h_power = p`` is multiplied
    by ``(h / table_h)**p``, so a ``log10`` of it shifts by ``p * log10(h / table_h)``. A table
    written in units with explicit powers of h has ``table_h = 1``; a table computed at one assumed
    Hubble constant (H0 = 70) has ``table_h = 0.7``.

    Worked example: a column of ``log10(M / (Msun h^-2))`` at ``table_h = 1`` has ``h_power = -2``,
    so at ``h = 0.73`` the h-free value is ``log_m - 2 log10(0.73)``. The same column from a table
    at ``table_h = 0.7`` gives ``log_m - 2 log10(0.73 / 0.7)``.

    ``h`` and ``table_h`` must be finite real scalars greater than zero; ``h_power`` and
    ``imf_shift_dex`` finite real scalars; a bool is refused for each (``ValueError``). The shift is
    computed on Python floats and added to ``numpy.asarray(log_m)`` in one NumPy operation, so a
    float32 array stays float32, a float64 array stays float64 and a Python scalar returns a NumPy
    float64. NaN in the data propagates.
    """
    shift = _log_shift(h_power, h, table_h, imf_shift_dex)
    return np.asarray(log_m) + shift


def convert_density(phi, h_power, h, table_h=1.0):
    """Convert a number or mass density to the simulation's h.

    Returns ``phi * (h / table_h)**h_power``; the h convention is stated in
    :func:`convert_log_mass`. The argument domain and the result dtype are as there (``phi`` keeps
    its floating dtype; a Python scalar returns a NumPy float64).
    """
    h_power = _real_scalar(h_power, "h_power")
    h = _real_scalar(h, "h", positive=True)
    table_h = _real_scalar(table_h, "table_h", positive=True)
    return np.asarray(phi) * ((h / table_h) ** h_power)


def convert_log_density(log_phi, h_power, h, table_h=1.0, imf_shift_dex=0.0):
    """Convert a ``log10`` density to the simulation's h and IMF.

    Returns ``log_phi + h_power * log10(h / table_h) + imf_shift_dex``. A mass density shifts with
    the IMF as a mass does. The h convention, argument domain and result dtype are as in
    :func:`convert_log_mass`.
    """
    shift = _log_shift(h_power, h, table_h, imf_shift_dex)
    return np.asarray(log_phi) + shift


def _is_int(value):
    """Return True for a Python or NumPy integer that is not a bool."""
    return isinstance(value, (int, np.integer)) and not isinstance(value, bool)


def binned_median(x, y, edges, min_count, n_boot, seed):
    """Reduce paired data to the median of ``y`` in bins of ``x``, with a bootstrap scatter.

    Returns ``(centres, median, sigma, count)``, each an array with one entry per bin.

    Pairs where ``x`` or ``y`` is NaN are dropped first. Bin ``i`` is ``[edges[i], edges[i+1])``,
    except that the last bin is closed on the right; points outside ``[edges[0], edges[-1]]`` are
    ignored. ``centres`` are the bin midpoints and ``count`` the number of points in each bin.
    ``median`` is ``numpy.median`` of the bin's ``y``. ``sigma`` is the standard deviation
    (``ddof=1``) of ``n_boot`` medians, each of a resample of the bin's points with replacement,
    drawn from one ``numpy.random.default_rng(seed)`` generator in bin order. ``median`` and
    ``sigma`` are NaN where ``count < min_count``. The exact draws behind ``sigma`` are not part of
    the contract.

    Raises ``ValueError`` for ``edges`` that are not one-dimensional, shorter than 2 or not strictly
    increasing; ``x`` and ``y`` that are not one-dimensional or differ in length; a ``min_count``
    that is not an integer >= 1; or an ``n_boot`` that is not an integer >= 2. ``seed`` goes to
    ``numpy.random.default_rng`` unvalidated.
    """
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    edges = np.asarray(edges, dtype=np.float64)
    if edges.ndim != 1 or edges.size < 2:
        raise ValueError("edges must be one-dimensional with at least 2 entries")
    if not np.all(np.diff(edges) > 0):
        raise ValueError("edges must be strictly increasing")
    if x.ndim != 1 or y.ndim != 1 or x.shape != y.shape:
        raise ValueError("x and y must be one-dimensional and of the same length")
    if not _is_int(min_count) or min_count < 1:
        raise ValueError(f"min_count must be an integer >= 1, got {min_count!r}")
    if not _is_int(n_boot) or n_boot < 2:
        raise ValueError(f"n_boot must be an integer >= 2, got {n_boot!r}")

    keep = ~(np.isnan(x) | np.isnan(y))
    x, y = x[keep], y[keep]
    rng = np.random.default_rng(seed)

    n_bins = edges.size - 1
    centres = 0.5 * (edges[:-1] + edges[1:])
    median = np.full(n_bins, np.nan)
    sigma = np.full(n_bins, np.nan)
    count = np.zeros(n_bins, dtype=np.int64)
    for i in range(n_bins):
        upper = (x <= edges[i + 1]) if i == n_bins - 1 else (x < edges[i + 1])
        in_bin = y[(x >= edges[i]) & upper]
        count[i] = in_bin.size
        if in_bin.size < min_count:
            continue
        median[i] = np.median(in_bin)
        picks = rng.integers(0, in_bin.size, size=(int(n_boot), in_bin.size))
        sigma[i] = np.std(np.median(in_bin[picks], axis=1), ddof=1)
    return centres, median, sigma, count
