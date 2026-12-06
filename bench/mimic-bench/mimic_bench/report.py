"""The report: ``report.md``, its figures and ``report.json``, from a calibration's stored outputs.

What it reads. The calibration spec and a fit definition (loaded as every command loads them), and
any of the stored outputs the earlier commands wrote: n07's sensitivity analysis
(``<store>/emulators/<id>/sensitivity-ss<N>-<hash>.json``), a region directory written by ``region
--posterior`` (``region.json``, ``region.npz``, ``posterior.json``, ``posterior-draws.npz``), a
``benchmark.json``, a ``check.json`` and a confirmation (``confirm-<h>.json``). It fits no
emulator, runs no Mimic and recomputes no region, posterior, score or check: every number it
writes is a value one of those files holds, or one computed from a stored file by a stated rule
(each parameter's two flags by :func:`mimic_bench.posterior.classify` on the summary
``posterior.json`` records, and the posterior CDF at the shipped value from the stored draws,
which may be thinned). The region and posterior files are read and checked by
:func:`mimic_bench.region.read_region_directory` and :func:`mimic_bench.posterior.read_posterior`.

What it refuses (:class:`ReportError`, exit 1), before writing anything: an input whose
identities do not match the spec and the fit definition (the spec file's SHA-256, the fit
definition's identity, the spec's current reducer-set identity and searched parameters, as each
file records them); a region directory without its four files, or whose ``region.npz`` or
``posterior-draws.npz`` is not the file its JSON records by SHA-256, or whose posterior is of
another format version than :data:`mimic_bench.posterior.FORMAT_VERSION` (checked before any
other of its fields; refit the emulator and compute a new region with ``--posterior``), records
another ``region.json`` or another inert coordinate, or whose summary's rows are not the searched
parameters in their order then the inert coordinate; a benchmark of a layout other than
:data:`mimic_bench.benchmark_base.BENCHMARK_FORMAT_VERSION` (a best made by a polish is placed by
its start, batch and role, having no generation), or of another region, posterior or emulator than
the region given; a sensitivity analysis that is not under the store's directory of the emulator it
records (``<store>/emulators/<id>/``), or is of another emulator than the region's or the
benchmark's, or of other inputs; a check of another run than the benchmark's best; a confirmation
without ``--benchmark`` or of another benchmark file or best run; a file that is unreadable or not
of the layout its command writes (a missing field, or a value that is not a number or a flag where
the report reads one: every field of an input is read through :class:`Record`, so only those are
refused, and a fault in the report's own code or in rendering is an error, exit 2); an ``--out``
that exists or lies inside the store (the store's files are written holding its lock, the report
without it); a width threshold outside (0, 1]; a store that does not exist or is locked.

The report (``report.md``), in order: the inputs; the parameter table (every searched parameter
with its description and reason from the package's ``parameter_ranges.yaml``, its searched range
and scale, and, from the posterior, its 68% and 90% intervals, its non-implausible minimum and
maximum, its 90% width as a fraction of its searched range in its scale coordinate and its two
flags, *constrained* (that fraction at most ``--width-threshold``) and *degenerate* (``|r|`` above
the ``r_threshold``, 0.5, with another searched parameter; a parameter may be both); then, last
and marked, the inert coordinate the posterior samples (no run file carries it), judged against
the searched parameters, its region cell stating the region's conditioned value, since the region's
ranges are judged there; then every run-file key
held at the template's value, switches included); where the shipped parameter values sit (their
``I`` per column and second-largest ``I`` as ``region`` recorded them, and each parameter's
posterior CDF at its shipped value, the fraction of stored draws below it); the sensitivity tables
per statistic, led by a matrix of statistic by parameter (the parameters grouped by the modules that
declare them); the region (its volume fraction and interval, the denominators, the dropped
columns, the best attainable point of an empty region, and a corner figure of the 2-D
non-implausible fractions); the benchmark (its label, score breakdown, consistency, agreement
values and one figure per fitted statistic, the best run against the target with error bars);
the held-back check (its residuals and chi^2 per point with the sigmas and noise variance they
rest on, and one figure per held-back statistic, every matched table row its own point, marked
held back); and the confirmation's comparison. The benchmark's agreement verdict rests on its own
classification, made with the thresholds ``benchmark.json`` records: the report prints them, cited
``[benchmark]``, beside the verdict, names the parameters the benchmark judged constrained (or
says it judged none), and says so when those thresholds differ from the report's own, which the
parameter table uses. It prints rather than refuses: the report takes no ``--r-threshold``, so a
benchmark judged with another one could otherwise never be reported.

Tracing (the Campaign Manager's ruling on the citation form). Every number in ``report.md`` is
written as ``<value> [<tag>]``, the tag naming the one file it comes from; the *Sources* table at
the top resolves each tag to that file's path, relative to the spec's store (every stored output
lives under it; the spec, the run-file template, ``parameter_ranges.yaml`` and the fit definition
are repository files, reached by ``../`` paths), and its SHA-256. Tags are unique, each names one
file, and the table lists only the files some number cites (:class:`Sources`). The thresholds the
command was given are written to ``report.json`` beside ``report.md`` (with every input's path and
SHA-256 and the identities they rest on), which the tag ``[settings]`` names. Text that is not a
number (names, labels such as ``[9.5, 9.6)``, keys and hashes) is written in code spans, so the
numbers outside them are exactly the cited values. A figure is not a number: its caption names the
file it is drawn from without a tag (``region.npz``, which holds no number of the text, is then
not listed; ``report.json`` lists every input read).

The output directory. ``--out`` must not exist: a report is never written over another (another
file may cite it). Everything is computed and every figure rendered in memory first, holding the
store lock while the inputs are read and with it released afterwards; then the directory is
created and ``figures/*.png``, ``report.json`` and ``report.md`` are written.

Figures are drawn with matplotlib's Agg canvas (``matplotlib.figure.Figure`` and
``FigureCanvasAgg``; no pyplot state, no interactive backend), imported when a figure is drawn.

Usage:
    report_command(spec_path, repo_root, fit_path, out=Path("report"), region=Path("regions/..."))
"""

from __future__ import annotations

import io
import json
import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np
from mimic_bench.benchmark_base import read_benchmark_file
from mimic_bench.calibration_spec import CalibrationSpec, load_calibration_spec
from mimic_bench.component_contracts import target_columns
from mimic_bench.fit_definition import FitDefinition, load_fit_definition
from mimic_bench.metadata import read_parameter_modules
from mimic_bench.multi_emulator import EMULATORS
from mimic_bench.posterior import (
    ESS_SHORT,
    LENGTH_SHORT,
    POSTERIOR_JSON,
    POSTERIOR_NPZ,
    RHAT_SHORT,
    RHAT_UNAVAILABLE,
    WINDOW_SHORT,
    ParameterClass,
    Summary,
    classify,
    read_posterior,
)
from mimic_bench.provenance import sha256_bytes
from mimic_bench.reduction import reducer_set_identity
from mimic_bench.region import (
    REGION_JSON,
    REGION_NPZ,
    VOLUME_INTERVAL_SCOPE,
    read_region_directory,
)
from mimic_bench.statistics import StatisticError, load_mimic_helpers
from mimic_bench.store_files import StoreLock
from mimic_bench.training import input_names

FORMAT_VERSION = 1

REPORT_MD = "report.md"
REPORT_JSON = "report.json"
FIGURES = "figures"

DEFAULT_WIDTH_THRESHOLD = 0.70
"""D4 item 6(a): a parameter is constrained when its 90% width is at most this fraction."""

DEFAULT_R_THRESHOLD = 0.5
"""A parameter is degenerate when ``|r|`` with another parameter exceeds this."""

LEVELS = (0.68, 0.90)
"""The posterior interval levels the parameter table shows."""

TAG_PATTERN = re.compile(r"\[([a-z][a-z0-9.-]*)\]")
"""A source tag as it follows a number: ``[region]``, ``[region.npz]``."""

NOT_FINITE = "not finite"
"""How a value a file records as JSON null (a non-finite number) is written."""


class ReportError(ValueError):
    """A report that cannot be made as asked: a refused input (exit 1)."""


# Records read from the input files.


def _wrap(value: Any, path: Path, trail: tuple[str, ...]) -> Any:
    if isinstance(value, dict) and not isinstance(value, Record):
        return Record(value, path, trail)
    if isinstance(value, list) and not isinstance(value, RecordList):
        return RecordList(value, path, trail)
    return value


class Record(dict):
    """A JSON object read from an input file. A missing field is a refused input
    (:class:`ReportError`) naming the file and the field; nested objects and arrays come back as
    :class:`Record` and :class:`RecordList`, so every field access on an input is checked and
    nothing else (a fault in the report's own code or in rendering stays an error, exit 2)."""

    def __init__(self, data: Mapping[str, Any], path: Path, trail: tuple[str, ...] = ()) -> None:
        super().__init__(data)
        self.path = Path(path)
        self.trail = trail

    def where(self, key: Any = None) -> str:
        """``<file>: <field path>``."""
        trail = self.trail if key is None else (*self.trail, str(key))
        return f"{self.path}: {'.'.join(trail) or 'the document'}"

    def __getitem__(self, key: Any) -> Any:
        try:
            value = super().__getitem__(key)
        except KeyError:
            raise ReportError(f"{self.where(key)}: no such field") from None
        return _wrap(value, self.path, (*self.trail, str(key)))

    def get(self, key: Any, default: Any = None) -> Any:
        return _wrap(super().get(key, default), self.path, (*self.trail, str(key)))

    def number(self, key: Any) -> float:
        """The field as a finite or non-finite float (JSON null as NaN).

        Raises:
            ReportError: If it is missing or not a number.
        """
        value = self[key]
        if value is None:
            return math.nan
        if not _is_number(value):
            raise ReportError(f"{self.where(key)}: {value!r} is not a number")
        return float(value)

    def flag(self, key: Any) -> bool:
        """The field as true or false.

        Raises:
            ReportError: If it is missing or not a boolean.
        """
        value = self[key]
        if not isinstance(value, bool):
            raise ReportError(f"{self.where(key)}: {value!r} is not true or false")
        return value


class RecordList(list):
    """A JSON array read from an input file (see :class:`Record`)."""

    def __init__(self, data: Sequence[Any], path: Path, trail: tuple[str, ...] = ()) -> None:
        super().__init__(data)
        self.path = Path(path)
        self.trail = trail

    def __getitem__(self, index: Any) -> Any:
        try:
            value = super().__getitem__(index)
        except (IndexError, TypeError):
            trail = ".".join(self.trail)
            raise ReportError(f"{self.path}: {trail}: no item {index!r}") from None
        return _wrap(value, self.path, (*self.trail, str(index)))

    def __iter__(self):
        for index, value in enumerate(super().__iter__()):
            yield _wrap(value, self.path, (*self.trail, str(index)))


def _records(value: Any, where: str) -> RecordList:
    """``value`` as a list of records.

    Raises:
        ReportError: If it is not a list.
    """
    if not isinstance(value, list):
        raise ReportError(f"{where}: {value!r} is not a list")
    return value


# Sources and citations.


@dataclass(frozen=True)
class Source:
    """One file numbers are cited from.

    Attributes:
        tag: Its tag, unique within the report.
        path: The file.
        sha256: Its SHA-256, of the bytes read.
        what: What it is, for the Sources table.
    """

    tag: str
    path: Path
    sha256: str
    what: str


class Sources:
    """The report's source files, by tag: each tag names one file, and only the cited ones are
    listed (:meth:`listed`)."""

    def __init__(self, store: Path) -> None:
        self.store = Path(store)
        self._sources: dict[str, Source] = {}
        self._cited: set[str] = set()

    def add(self, tag: str, path: Path, data: bytes, what: str) -> None:
        """Register ``path`` (whose bytes were ``data``) under ``tag``.

        Raises:
            ValueError: If ``tag`` is not a tag or is registered for another file.
        """
        if not TAG_PATTERN.fullmatch(f"[{tag}]"):
            raise ValueError(f"{tag!r} is not a source tag")
        source = Source(tag, Path(path), sha256_bytes(data), what)
        known = self._sources.get(tag)
        if known is not None and known.path.resolve() != source.path.resolve():
            raise ValueError(f"tag [{tag}] already names {known.path}")
        self._sources[tag] = source

    def path(self, tag: str) -> Path:
        """The file registered under ``tag``."""
        return self._sources[tag].path

    def relative(self, tag: str) -> str:
        """The file's path relative to the store."""
        return os.path.relpath(self._sources[tag].path.resolve(), self.store.resolve())

    def cite(self, tag: str) -> str:
        """``[tag]``, marking the file cited.

        Raises:
            KeyError: If no file is registered under ``tag``.
        """
        if tag not in self._sources:
            raise KeyError(f"no source tagged [{tag}]")
        self._cited.add(tag)
        return f"[{tag}]"

    def listed(self) -> list[Source]:
        """The cited sources, in registration order."""
        return [source for tag, source in self._sources.items() if tag in self._cited]


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float, np.integer, np.floating)) and not isinstance(value, bool)


def _format(value: Any) -> str:
    """A number as the report writes it: an integer as is, a float to 6 significant digits, a
    non-finite one (or JSON null) as :data:`NOT_FINITE`.

    Raises:
        TypeError: If ``value`` is neither a number nor None.
    """
    if value is None:
        return NOT_FINITE
    if not _is_number(value):
        raise TypeError(f"{value!r} is not a number")
    if isinstance(value, (int, np.integer)):
        return str(int(value))
    value = float(value)
    return f"{value:.6g}" if math.isfinite(value) else NOT_FINITE


def _code(text: Any) -> str:
    """Text written in a code span (no number in it is a cited value)."""
    return f"`{str(text).replace('`', chr(39))}`"


def _flag(value: bool) -> str:
    return "yes" if value else "no"


class Writer:
    """The report's Markdown, with :meth:`n` writing a cited number."""

    def __init__(self, sources: Sources) -> None:
        self.sources = sources
        self.lines: list[str] = []

    def n(self, value: Any, tag: str) -> str:
        """``<value> [tag]``.

        Raises:
            ReportError: If ``value`` (read from the file ``tag`` names) is not a number.
        """
        try:
            text = _format(value)
        except TypeError:
            raise ReportError(
                f"{self.sources.path(tag)}: {value!r} is not a number where the report reads one"
            ) from None
        return f"{text} {self.sources.cite(tag)}"

    def pair(self, values: Any, tag: str) -> str:
        """``<low> [tag] to <high> [tag]``.

        Raises:
            ReportError: If ``values`` is not two numbers.
        """
        if not isinstance(values, (list, tuple)) or len(values) != 2:
            raise ReportError(f"{self.sources.path(tag)}: {values!r} is not a [low, high] pair")
        low, high = values
        return f"{self.n(low, tag)} to {self.n(high, tag)}"

    def flag(self, record: Record, key: str) -> str:
        """``yes`` or ``no`` for a boolean field (not a number, so not cited)."""
        return _flag(record.flag(key))

    def add(self, *lines: str) -> None:
        self.lines.extend(lines)

    def table(self, header: Sequence[str], rows: Sequence[Sequence[str]]) -> None:
        self.add(
            "| " + " | ".join(header) + " |",
            "|" + "---|" * len(header),
            *("| " + " | ".join(str(c) for c in row) + " |" for row in rows),
            "",
        )

    def text(self) -> str:
        return "\n".join(self.lines).rstrip("\n") + "\n"


# Reading the inputs.


def _read(path: Path, what: str) -> bytes:
    try:
        return Path(path).read_bytes()
    except OSError as exc:
        raise ReportError(f"{path}: cannot read the {what} ({exc.strerror})") from exc


def _read_json(path: Path, what: str) -> tuple[Record, bytes]:
    data = _read(path, what)
    try:
        document = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ReportError(f"{path}: not a readable {what} ({exc})") from exc
    if not isinstance(document, dict):
        raise ReportError(f"{path}: not a {what}")
    return Record(document, Path(path)), data


def _get(document: Mapping[str, Any], path: Path, *keys: str) -> Any:
    """``document[k1][k2]...``, refusing a missing field.

    Raises:
        ReportError: Naming the file and the field.
    """
    value: Any = document
    for key in keys:
        if not isinstance(value, Mapping) or key not in value:
            raise ReportError(f"{path}: no field {'.'.join(keys)}")
        value = value[key]
    return value


def _expect(path: Path, what: str, recorded: Any, expected: Any, against: str) -> None:
    if recorded != expected:
        raise ReportError(f"{path}: records {what} {recorded!r}, not {expected!r} ({against})")


@dataclass
class Inputs:
    """The loaded and checked inputs (see the module docstring)."""

    spec: CalibrationSpec
    fit: FitDefinition
    spec_sha256: str
    reducer_identity: str
    width_threshold: float
    r_threshold: float
    sources: Sources
    region: dict[str, Any] | None = None
    region_npz: dict[str, np.ndarray] | None = None
    posterior: dict[str, Any] | None = None
    summary: Summary | None = None
    draws: np.ndarray | None = field(default=None, repr=False)
    chain: np.ndarray | None = field(default=None, repr=False)
    sensitivity: dict[str, Any] | None = None
    benchmark: dict[str, Any] | None = None
    check: dict[str, Any] | None = None
    confirm: dict[str, Any] | None = None
    files: dict[str, tuple[Path, str]] = field(default_factory=dict)

    def register(self, tag: str, path: Path, data: bytes, what: str) -> None:
        self.sources.add(tag, path, data, what)
        self.files[tag] = (Path(path), sha256_bytes(data))


def check_width_threshold(value: Any) -> float:
    """The width threshold, a finite number in (0, 1].

    Raises:
        ReportError: Otherwise.
    """
    if not _is_number(value) or not (math.isfinite(value) and 0.0 < value <= 1.0):
        raise ReportError(f"--width-threshold {value!r} is not a number in (0, 1]")
    return float(value)


def check_out(out: Path, store: Path) -> None:
    """Refuse an ``--out`` that exists or resolves inside the store (the store's files are the
    commands' own, written holding its lock; the report writes without it).

    Raises:
        ReportError: Naming the directory.
    """
    if out.exists():
        raise ReportError(f"{out}: exists; a report is never written over another")
    resolved, root = out.resolve(), store.resolve()
    if resolved == root or root in resolved.parents:
        raise ReportError(f"{out}: inside the store {root}; write the report outside the store")


def _current_reducer_identity(spec: CalibrationSpec) -> str:
    try:
        return reducer_set_identity(spec, load_mimic_helpers(spec.repo_root))
    except StatisticError as exc:
        raise ReportError(str(exc)) from exc


def _check_common(inputs: Inputs, path: Path, document: Mapping[str, Any], *, fit: bool) -> None:
    """The spec file's SHA-256, the reducer-set identity and (with ``fit``) the fit identity."""
    spec_where = f"the spec file {inputs.spec.source}"
    _expect(
        path, "spec SHA-256", _get(document, path, "spec", "sha256"), inputs.spec_sha256, spec_where
    )
    _expect(
        path,
        "reducer set",
        _get(document, path, "reducer_set_identity"),
        inputs.reducer_identity,
        "the spec's current reducer-set identity",
    )
    if fit:
        _expect(
            path,
            "fit definition",
            _get(document, path, "fit_definition", "identity"),
            inputs.fit.identity,
            f"the fit definition {inputs.fit.source}",
        )


def _load_npz(path: Path, data: bytes, names: Sequence[str]) -> dict[str, np.ndarray]:
    try:
        with np.load(io.BytesIO(data)) as npz:
            return {name: np.asarray(npz[name]) for name in names}
    except (OSError, ValueError, KeyError) as exc:
        raise ReportError(f"{path}: not a readable archive with {list(names)} ({exc})") from exc


def _load_region(inputs: Inputs, directory: Path) -> None:
    directory = Path(directory)
    files = (REGION_JSON, REGION_NPZ, POSTERIOR_JSON, POSTERIOR_NPZ)
    absent = [name for name in files if not (directory / name).is_file()]
    if absent:
        raise ReportError(
            f"{directory}: no {', '.join(absent)}; the report reads a region directory with the "
            "posterior `region --posterior` writes beside region.json"
        )
    region = read_region_directory(
        directory,
        inputs.spec,
        inputs.fit,
        reducer_identity=inputs.reducer_identity,
        spec_sha256=inputs.spec_sha256,
        error=ReportError,
    )
    path = region.path
    inputs.register("region", path, region.data, "region.json: the region (region)")
    inputs.region = Record(region.document, path)
    npz_path = directory / REGION_NPZ
    npz = _read(npz_path, "region archive")
    _expect(
        npz_path,
        "SHA-256",
        sha256_bytes(npz),
        _get(region.document, path, "npz", "sha256"),
        f"the one {path.name} records",
    )
    inputs.register("region.npz", npz_path, npz, "region.npz: the pair grids (region)")
    inputs.region_npz = _load_npz(
        npz_path, npz, ("pairs", "grid_fraction", "grid_inside", "non_implausible")
    )
    pairs, grids = inputs.region_npz["pairs"], inputs.region_npz["grid_fraction"]
    count = len(region.names)
    if (
        pairs.ndim != 2
        or pairs.shape[1:] != (2,)
        or grids.ndim != 3
        or grids.shape[0] != pairs.shape[0]
        or (pairs.size and (pairs.min() < 0 or pairs.max() >= count))
    ):
        raise ReportError(
            f"{npz_path}: pairs of shape {pairs.shape} and grids of shape {grids.shape} are not "
            f"the pair grids of {count} parameters"
        )

    posterior = read_posterior(
        directory,
        region,
        inputs.spec,
        inputs.fit,
        reducer_identity=inputs.reducer_identity,
        error=ReportError,
    )
    for level in LEVELS:
        if not any(math.isclose(v, level, abs_tol=1e-12) for v in posterior.levels):
            raise ReportError(f"{posterior.path}: levels {list(posterior.levels)} lack {level:g}")
    inputs.register(
        "posterior",
        posterior.path,
        posterior.data,
        "posterior.json: the posterior's summary (region --posterior)",
    )
    inputs.register(
        "draws",
        posterior.draws_path,
        posterior.draws,
        "posterior-draws.npz: the stored draws (the retained chain, thinned when it is long)",
    )
    inputs.posterior = Record(posterior.document, posterior.path)
    inputs.summary = posterior.summary
    inputs.draws = posterior.samples
    inputs.chain = posterior.full


def _load_sensitivity(inputs: Inputs, path: Path) -> None:
    document, data = _read_json(path, "sensitivity record")
    _expect(
        path,
        "reducer set",
        _get(document, path, "reducer_set_identity"),
        inputs.reducer_identity,
        "the spec's current reducer-set identity",
    )
    free = list(input_names(inputs.spec))
    recorded = _get(document, path, "free_inputs")
    conditioned = list(_get(document, path, "conditioned"))
    if sorted([*recorded, *conditioned]) != sorted(free):
        raise ReportError(
            f"{path}: the analysis's inputs {recorded + conditioned} are not the " f"spec's {free}"
        )
    emulator = _get(document, path, "emulator")
    held = (Path(inputs.spec.store) / EMULATORS / str(emulator)).resolve()
    if not held.is_dir() or Path(path).resolve().parent != held:
        raise ReportError(
            f"{path}: not under {held}, the store's directory of the emulator it records "
            f"({emulator}); the report reads the store's own sensitivity analyses"
        )
    for other, what in ((inputs.region, "region"), (inputs.benchmark, "benchmark")):
        if other is not None:
            _expect(path, "emulator", emulator, other.get("emulator"), f"the {what}'s emulator")
    inputs.register("sensitivity", path, data, "the emulator's sensitivity analysis (sensitivity)")
    inputs.sensitivity = document


def _load_benchmark(inputs: Inputs, path: Path) -> None:
    document, data = read_benchmark_file(path, inputs.spec, error=ReportError)
    document = Record(document, Path(path))
    _check_common(inputs, path, document, fit=True)
    if inputs.region is not None:
        region_tag, posterior_tag = inputs.files["region"], inputs.files["posterior"]
        _expect(
            path,
            "region SHA-256",
            _get(document, path, "region", "sha256"),
            region_tag[1],
            f"the SHA-256 of {region_tag[0]}",
        )
        _expect(
            path,
            "posterior SHA-256",
            _get(document, path, "posterior", "sha256"),
            posterior_tag[1],
            f"the SHA-256 of {posterior_tag[0]}",
        )
        _expect(
            path,
            "emulator",
            _get(document, path, "emulator"),
            inputs.region["emulator"],
            "the region's emulator",
        )
    inputs.register("benchmark", path, data, "benchmark.json: the swarms' best run (benchmark)")
    inputs.benchmark = document


def _load_check(inputs: Inputs, path: Path) -> None:
    document, data = _read_json(path, "check record")
    _check_common(inputs, path, document, fit=False)
    run = _get(document, path, "run")
    if inputs.benchmark is not None:
        _expect(path, "run", run, inputs.benchmark["best"]["key"], "the benchmark's best run")
    _get(document, path, "check", "statistics")
    inputs.register("check", path, data, "check.json: the held-back check (check)")
    inputs.check = document


def _load_confirm(inputs: Inputs, path: Path) -> None:
    if inputs.benchmark is None:
        raise ReportError(
            f"{path}: a confirmation is reported with the benchmark it confirms; "
            "give --benchmark"
        )
    document, data = _read_json(path, "confirmation record")
    _expect(
        path,
        "spec SHA-256",
        _get(document, path, "spec", "sha256"),
        inputs.spec_sha256,
        f"the spec file {inputs.spec.source}",
    )
    benchmark_path, benchmark_sha256 = inputs.files["benchmark"]
    _expect(
        path,
        "benchmark SHA-256",
        _get(document, path, "benchmark", "sha256"),
        benchmark_sha256,
        f"the SHA-256 of {benchmark_path}",
    )
    _expect(
        path,
        "spec-box run",
        _get(document, path, "runs", "spec_box", "key"),
        inputs.benchmark["best"]["key"],
        "the benchmark's best run",
    )
    _expect(
        path,
        "spec-box reducer set",
        _get(document, path, "runs", "spec_box", "reducer_set_identity"),
        inputs.reducer_identity,
        "the spec's current reducer-set identity",
    )
    inputs.register("confirm", path, data, "the confirmation on another box (confirm)")
    inputs.confirm = document


def load_inputs(
    spec_path: Path,
    repo_root: Path,
    fit_path: Path,
    *,
    sensitivity: Path | None = None,
    region: Path | None = None,
    benchmark: Path | None = None,
    check: Path | None = None,
    confirm: Path | None = None,
    width_threshold: float = DEFAULT_WIDTH_THRESHOLD,
    r_threshold: float = DEFAULT_R_THRESHOLD,
    out: Path | None = None,
) -> Inputs:
    """Load the spec and fit definition, then read and check every stored output given, holding
    the store lock while the outputs are read (see the module docstring).

    Raises:
        ReportError: For every refusal of the module docstring.
        CalibrationSpecError, FitDefinitionError, ExtensionError, MetadataError: As the spec and
            fit definition are loaded.
        StoreLockedError: If the store is locked.
    """
    width_threshold = check_width_threshold(width_threshold)
    spec = load_calibration_spec(Path(spec_path), Path(repo_root))
    fit = load_fit_definition(Path(fit_path), spec)
    if not Path(spec.store).is_dir():
        raise ReportError(f"store {spec.store} does not exist")
    if out is not None:
        check_out(Path(out), Path(spec.store))
    sources = Sources(spec.store)
    spec_data = _read(spec.source, "spec")
    inputs = Inputs(
        spec=spec,
        fit=fit,
        spec_sha256=sha256_bytes(spec_data),
        reducer_identity=_current_reducer_identity(spec),
        width_threshold=width_threshold,
        r_threshold=float(r_threshold),
        sources=sources,
    )
    inputs.register("spec", spec.source, spec_data, "the calibration spec")
    inputs.register(
        "template",
        spec.template,
        _read(spec.template, "template"),
        "the run-file template (the held values)",
    )
    ranges = spec.repo_root / "models" / spec.model / "parameter_ranges.yaml"
    inputs.register(
        "ranges",
        ranges,
        _read(ranges, "parameter ranges"),
        "the package's parameter ranges (descriptions, reasons, ranges)",
    )
    inputs.register("fit", fit.source, _read(fit.source, "fit definition"), "the fit definition")
    with StoreLock(spec.store):
        if region is not None:
            _load_region(inputs, Path(region))
        if benchmark is not None:
            _load_benchmark(inputs, Path(benchmark))
        if sensitivity is not None:
            _load_sensitivity(inputs, Path(sensitivity))
        if check is not None:
            _load_check(inputs, Path(check))
        if confirm is not None:
            _load_confirm(inputs, Path(confirm))
    return inputs


# Values computed from stored files.


def posterior_classes(
    summary: Summary, width_threshold: float, r_threshold: float
) -> dict[str, ParameterClass]:
    """Each summary row's classification by name (:func:`mimic_bench.posterior.classify` on the
    summary ``posterior.json`` records, as :func:`mimic_bench.posterior.read_posterior` returns
    it): a searched parameter judged against the other searched parameters only, as the benchmark
    judges it, and the inert coordinate against the searched parameters."""
    return {entry.name: entry for entry in classify(summary, width_threshold, r_threshold)}


def shipped_cdf(draws: np.ndarray, shipped_unit: Sequence[float]) -> list[float]:
    """Each parameter's posterior CDF at the shipped value: the fraction of draws whose unit
    coordinate is below the shipped point's (the unit coordinate is monotonic in the value)."""
    draws = np.asarray(draws, dtype=np.float64)
    return [
        float(np.count_nonzero(draws[:, d] < float(u)) / draws.shape[0])
        for d, u in enumerate(shipped_unit)
    ]


# The sections.


def _interval(entry: Record, level: float) -> Record:
    """The parameter's interval at ``level``.

    Raises:
        ReportError: If it has none.
    """
    for interval in _records(entry["intervals"], entry.where("intervals")):
        if math.isclose(interval.number("level"), level, abs_tol=1e-12):
            return interval
    raise ReportError(f"{entry.where('intervals')}: no interval at level {level:g}")


def _inputs_section(w: Writer, inputs: Inputs) -> None:
    fit = inputs.fit
    w.add(
        f"# Calibration report: {_code(fit.name)}",
        "",
        f"Spec {_code(inputs.spec.source.name)} (model {_code(inputs.spec.model)}, simulation "
        f"{_code(inputs.spec.simulation)}); fit definition {_code(fit.name)}, identity "
        f"{_code(fit.identity)}, implausibility cut {w.n(fit.implausibility_cut, 'fit')}; "
        f"reducer set {_code(inputs.reducer_identity)}.",
        "",
        "Every number is followed by the tag of the one file it comes from; the Sources table "
        "gives each file's path relative to the store and its SHA-256.",
        "",
    )


def _parameters_section(w: Writer, inputs: Inputs) -> None:
    spec = inputs.spec
    overridden = {o.name for o in spec.parameters.overrides if o.range is not None}
    w.add("## Parameters", "")
    posterior = inputs.posterior
    classes: dict[str, Any] = {}
    entries: dict[str, Any] = {}
    nonimp: dict[str, Any] = {}
    header = ["parameter", "description", "reason", "searched range", "scale"]
    inert = spec.inert_control
    if posterior is not None:
        classes = posterior_classes(inputs.summary, inputs.width_threshold, inputs.r_threshold)
        entries = {e["name"]: e for e in posterior["summary"]["parameters"]}
        for entry in inputs.region["ranges"] or ():
            nonimp[entry["name"]] = entry
        low, high = (w.n(level, "posterior") for level in LEVELS)
        w.add(
            f"Constrained: the width of the interval at level {high} at most "
            f"{w.n(inputs.width_threshold, 'settings')} of the searched range in the scale "
            f"coordinate; degenerate: abs r above {w.n(inputs.r_threshold, 'settings')} with "
            "another searched parameter (both by the posterior's classify, from the summary the "
            "posterior records; a parameter may be both). The last row is the inert coordinate "
            f"{_code(inert.name)}, which no run file carries: the posterior samples it flat on its "
            "range, and it is judged degenerate against the searched parameters, never they "
            "against it. The non-implausible min-max is the region's, judged with the inert "
            "coordinate at the region's value; the posterior, which samples it, can reach beyond "
            "it. Intervals and ranges are in physical units.",
            "",
        )
        header += [
            f"interval at level {low}",
            f"interval at level {high}",
            "non-implausible min-max (at the region's inert value)",
            "width / searched range",
            "constrained",
            "degenerate",
        ]
    else:
        w.add("No region directory given: the posterior's columns are left out.", "")
    rows = []
    for parameter in spec.parameters.searched:
        tag = "spec" if parameter.name in overridden else "ranges"
        row = [
            _code(parameter.name),
            parameter.description,
            parameter.reason,
            w.pair(parameter.range, tag),
            _code(parameter.scale),
        ]
        if posterior is not None:
            entry = entries[parameter.name]
            cls = classes[parameter.name]
            ranged = nonimp.get(parameter.name)
            row += [
                w.pair(_interval(entry, 0.68)["physical"], "posterior"),
                w.pair(_interval(entry, 0.90)["physical"], "posterior"),
                "empty region" if ranged is None else w.pair(ranged["physical"], "region"),
                w.n(cls.width, "posterior"),
                _flag(cls.constrained),
                f"{_flag(cls.degenerate)} (max abs r "
                f"{w.n(None if math.isnan(cls.max_abs_r) else cls.max_abs_r, 'posterior')}"
                + (f"; with {', '.join(_code(p) for p in cls.partners)}" if cls.partners else "")
                + ")",
            ]
        rows.append(row)
    if posterior is not None:
        entry, cls = entries[inert.name], classes[inert.name]
        unit = inputs.region["settings"]["inert"]
        rows.append(
            [
                f"{_code(inert.name)} (inert coordinate)",
                "the inert coordinate: a design coordinate no run file carries",
                "sampled flat on its range, so its width measures the emulator, not the model",
                w.pair(inert.range, "spec"),
                _code(inert.scale),
                w.pair(_interval(entry, 0.68)["physical"], "posterior"),
                w.pair(_interval(entry, 0.90)["physical"], "posterior"),
                f"the region conditions it at unit value {w.n(unit, 'region')}",
                w.n(cls.width, "posterior"),
                _flag(cls.constrained),
                f"{_flag(cls.degenerate)} (max abs r with the searched parameters "
                f"{w.n(None if math.isnan(cls.max_abs_r) else cls.max_abs_r, 'posterior')}"
                + (f"; with {', '.join(_code(p) for p in cls.partners)}" if cls.partners else "")
                + ")",
            ]
        )
    w.table(header, rows)
    w.add("### Held at the template's value", "")
    held_rows = []
    for held in spec.held_fixed:
        value = w.n(held.value, "template") if _is_number(held.value) else _code(held.value)
        held_rows.append([_code(held.key), value, held.reason])
    w.table(["run-file key", "value", "why held"], held_rows)


def _shipped_section(w: Writer, inputs: Inputs) -> None:
    region = inputs.region
    shipped = region["shipped"]
    names = [parameter.name for parameter in inputs.spec.parameters.searched]
    cdf = shipped_cdf(inputs.draws, [shipped["unit"].number(name) for name in names])
    w.add(
        "## The shipped parameter values",
        "",
        f"Largest I {w.n(shipped['largest'], 'region')} "
        f"({_code(' '.join(map(str, shipped['largest_column'])))}), "
        f"second-largest I {w.n(shipped['second_largest'], 'region')} "
        f"({_code(' '.join(map(str, shipped['second_largest_column'])))}): "
        f"{'non-implausible' if shipped.flag('non_implausible') else 'implausible'}.",
        "",
    )
    w.table(
        ["column", "I"],
        [[_code(f"{c['statistic']} {c['label']}"), w.n(c["I"], "region")] for c in shipped["I"]],
    )
    w.table(
        ["parameter", "shipped value", "posterior CDF at it"],
        [
            [_code(name), w.n(shipped["physical"][name], "region"), w.n(q, "draws")]
            for name, q in zip(names, cdf, strict=True)
        ],
    )


UNGROUPED = "ungrouped"
"""The matrix's group for a searched parameter no module declares."""


def _sensitivity_matrix(
    w: Writer,
    document: Record,
    fit: FitDefinition,
    parameters: Sequence[str],
    modules: Mapping[str, Sequence[str]],
) -> None:
    """The sensitivity matrix: a row per statistic, a column per searched parameter.

    The parameters run by their first module, then in ``parameters`` order, those no module
    declares last; the first row names each one's modules. A cell is the statistic's column with
    the largest total index for the parameter's input ``u_<name>``, or dashes when no column has
    one.
    """
    order = sorted(
        range(len(parameters)),
        key=lambda i: (parameters[i] not in modules, modules.get(parameters[i], ("",))[0], i),
    )
    names = [parameters[i] for i in order]
    w.add(
        "### Summary",
        "",
        "Each cell is the column of the statistic with the largest total index for the "
        "parameter's input `u_<name>`: that index, the direction of the change, the range it "
        "moves the column over and the column's label; and, for a column the fit masks, that "
        "range as a multiple of the column's sigma_obs. The parameters are grouped by the modules "
        f"that declare them, each under every module that does, and {UNGROUPED} when none does.",
        "",
    )
    rows = [
        [
            "module",
            *(
                ", ".join(_code(m) for m in modules[n]) if n in modules else UNGROUPED
                for n in names
            ),
        ]
    ]
    for statistic in document["statistics"]:
        try:
            sigmas = {o.column.label: o.sigma for o in fit.observed(statistic["name"])}
        except KeyError:  # a statistic outside the fit
            sigmas = {}
        row = [_code(statistic["name"])]
        for name in names:
            found = [
                (entry.number("total"), column, entry)
                for column in statistic["columns"]
                for entry in column["inputs"]
                if entry["input"] == f"u_{name}"
            ]
            found = [item for item in found if math.isfinite(item[0])]
            if not found:
                row.append("-")
                continue
            _, column, entry = max(found, key=lambda item: item[0])
            cell = (
                f"{w.n(entry['total'], 'sensitivity')} {entry['direction']}, "
                f"{w.n(entry['range'], 'sensitivity')} {statistic['range_units']} at "
                f"{_code(column['label'])}"
            )
            sigma = sigmas.get(column["label"], 0.0)
            if math.isfinite(sigma) and sigma > 0 and math.isfinite(entry.number("range")):
                cell += f" ({w.n(entry.number('range') / sigma, 'sensitivity')} sigma_obs)"
            row.append(cell)
        rows.append(row)
    w.table(["statistic", *(_code(n) for n in names)], rows)


def _sensitivity_section(w: Writer, inputs: Inputs) -> None:
    document = inputs.sensitivity
    settings = document["settings"]
    w.add(
        "## Sensitivity",
        "",
        f"Emulator {_code(document['emulator'])}, SubSteps "
        f"{w.n(settings['substeps'], 'sensitivity')}, main design n "
        f"{w.n(settings['n'], 'sensitivity')}, "
        f"{w.n(settings['draws'], 'sensitivity')} emulator draws (of the latent function). "
        "Inert inputs: "
        + (", ".join(_code(name) for name in document["inert_inputs"]) or "none")
        + ".",
        "",
    )
    spec = inputs.spec
    _sensitivity_matrix(
        w,
        document,
        inputs.fit,
        [parameter.name for parameter in spec.parameters.searched],
        read_parameter_modules(Path(spec.repo_root) / "models" / spec.model),
    )
    for statistic in document["statistics"]:
        w.add(f"### {_code(statistic['name'])} ({_code(statistic['kind'])})", "")
        if not statistic["columns"]:
            w.add("No supported column.", "")
            continue
        rows = []
        for column in statistic["columns"]:
            for entry in column["inputs"]:
                role = (
                    "acts only together"
                    if entry["acts_only_together"]
                    else "moves it" if entry["moves"] else ""
                )
                rows.append(
                    [
                        _code(column["label"]),
                        _code(entry["input"]),
                        w.n(entry["first"], "sensitivity"),
                        w.n(entry["total"], "sensitivity"),
                        w.n(entry["total_draws"]["sd"], "sensitivity"),
                        role,
                        w.n(entry["range"], "sensitivity"),
                        entry["direction"],
                    ]
                )
        w.table(
            [
                "column",
                "input",
                "first",
                "total",
                "total sd (draws)",
                "role",
                f"range ({statistic['range_units']})",
                "direction",
            ],
            rows,
        )


def _validation_line(record: Record | None) -> list[str]:
    """The emulator validation a document records, as one line (empty for a document without it)."""
    if record is None:
        return []

    def described(entry: Record) -> str:
        digest = entry["sha256"]
        if not isinstance(digest, str):
            raise ReportError(f"{entry.where('sha256')}: {digest!r} is not a string")
        marginal = " (marginal)" if entry.flag("marginal") else ""
        return f"{_code(entry['file'])} {entry['verdict']}{marginal} sha256 {_code(digest[:12])}"

    found = ", ".join(described(entry) for entry in record["records"])
    reason = f" ({record['reason']})" if "reason" in record else ""
    return [f"Emulator validation: {record['status']}{reason}; records: {found or 'none'}.", ""]


def _change_line(w: Writer, change: Any) -> list[str]:
    """The stored stopping-rule line of a region's change block, or nothing when it records none."""
    if not isinstance(change, Record) or change.get("stop_below") is None:
        return []
    met = "met" if change.flag("stop_met") else "not met"
    return [
        f"Stopping rule (change below {w.n(change['stop_below'], 'region')}): {met}.",
        "",
    ]


def _warnings(region: Record) -> list[str]:
    """A region's stored warnings (none when it records none).

    Raises:
        ReportError: If ``warnings`` is present and not a list of strings.
    """
    warnings = region.get("warnings")
    if warnings is None:
        return []
    if not isinstance(warnings, list) or not all(isinstance(entry, str) for entry in warnings):
        raise ReportError(f"{region.where('warnings')}: {warnings!r} is not a list of strings")
    return list(warnings)


def _region_section(w: Writer, inputs: Inputs) -> None:
    region = inputs.region
    volume, columns, settings = region["volume"], region["masked_columns"], region["settings"]
    w.add(
        "## The region",
        "",
        f"Sample n {w.n(settings['n'], 'region')}, seed {w.n(settings['seed'], 'region')}, "
        f"SubSteps {w.n(settings['substeps'], 'region')}, inert coordinate "
        f"{w.n(settings['inert'], 'region')}.",
        "",
        f"Volume fraction {w.n(volume['fraction'], 'region')} "
        f"({w.n(volume['non_implausible'], 'region')} of {w.n(volume['sample'], 'region')} "
        f"points), interval {w.pair(volume['interval'], 'region')} "
        f"({_code(volume['interval_method'])}; {VOLUME_INTERVAL_SCOPE}).",
        "",
        *_change_line(w, region.get("change")),
        *[line for warning in _warnings(region) for line in (f"Warning: {_code(warning)}", "")],
        *_validation_line(region.get("validation")),
        f"Denominators: declared columns {w.n(columns['declared'], 'region')}, emulated "
        f"{w.n(columns['emulated'], 'region')}, usable {w.n(columns['usable'], 'region')}.",
        "",
    )
    if columns["dropped"]:
        w.table(
            ["dropped column", "reason"],
            [
                [_code(f"{d['statistic']} {d['label']}"), _code(d["reason"])]
                for d in columns["dropped"]
            ],
        )
    best = region["best_attainable"]
    if best is not None:
        w.add(
            f"Empty region: {best['label']}, second-largest I "
            f"{w.n(best['second_largest'], 'region')}, volume fraction below "
            f"{w.n(best['rule_of_three_upper_bound'], 'region')} (rule of three).",
            "",
        )
    w.add(
        "Figure `figures/corner.png`: the non-implausible fraction on each pair's grid, drawn "
        f"from {_code(inputs.files['region.npz'][0].name)} beside the region.",
        "",
    )
    convergence = inputs.posterior["convergence"]
    ess = {entry["name"]: entry["ess"] for entry in convergence["parameters"]}
    settings = inputs.posterior["settings"]
    w.add(
        f"Posterior: {w.n(convergence['retained_draws'], 'posterior')} retained draws, ESS target "
        f"{w.n(settings['ess_target'], 'posterior')}, converged "
        f"{w.flag(convergence, 'converged')}"
        + "".join(
            f"; short of it: {_code(entry['name'])} {text}"
            for entry in convergence["shortfall"]
            if entry["name"] in ess
            for text in _shortfall_texts(w, entry, ess[entry["name"]], settings)
        )
        + f"; the prior's support is {_code(inputs.posterior['prior_support'])}. The region "
        "above is judged with the inert coordinate at its recorded value; the posterior samples "
        "it, so its draws can reach beyond the region's ranges.",
        "",
    )


def _shortfall_texts(w: Writer, entry: Record, ess: Any, settings: Record) -> list[str]:
    """The posterior line's text for one coordinate's shortfall: each condition its ``kinds``
    name, by its own reason (a posterior that records no ``kinds``, all of whose shortfalls were
    judged on the ESS, by its ESS figure).

    Raises:
        ReportError: If ``kinds`` is present but not a non-empty list, or holds a kind the
            posterior does not name.
    """
    if "kinds" not in entry:
        return [f"ESS {w.n(ess, 'posterior')}"]
    kinds = entry["kinds"]
    if not isinstance(kinds, list) or not kinds:
        raise ReportError(
            f"{entry.where('kinds')}: {kinds!r} is not a non-empty list of shortfall kinds"
        )
    texts = []
    for kind in kinds:
        if kind == WINDOW_SHORT:
            texts.append("tau not settled (no Sokal window, or a walker that never moves)")
        elif kind == ESS_SHORT:
            texts.append(f"ESS {w.n(ess, 'posterior')}")
        elif kind == LENGTH_SHORT:
            texts.append(f"chain shorter than {w.n(settings['min_chain_taus'], 'posterior')} tau")
        elif kind == RHAT_SHORT:
            texts.append(f"split R-hat above {w.n(settings['rhat_max'], 'posterior')}")
        elif kind == RHAT_UNAVAILABLE:
            texts.append("split R-hat unavailable")
        else:
            raise ReportError(f"{entry.where('kinds')}: {kind!r} is not a shortfall kind")
    return texts


def _figure_name(prefix: str, statistic: str) -> str:
    return f"{prefix}-{re.sub(r'[^A-Za-z0-9_.-]', '_', statistic)}.png"


def _limits(
    w: Writer, entries: Sequence[Record], tag: str, statistic: str | None = None
) -> list[str]:
    """The sentence naming each entry that carries ``sense`` (a scored column, or a checked point
    of ``statistic``, with its table rows when it records them, so points sharing a label are told
    apart), its sense and whether it is satisfied (residual 0) or violated, its residual cited from
    ``tag``; none without one.

    Raises:
        ReportError: If a ``sense`` is not ``upper`` or ``lower``.
    """
    parts = []
    for entry in entries:
        if "sense" not in entry:
            continue
        if entry["sense"] not in ("upper", "lower"):
            raise ReportError(f"{entry.where('sense')}: {entry['sense']!r} is not upper or lower")
        residual = entry.number("residual")
        if math.isnan(residual):
            status = "no model value"
        else:
            verdict = "satisfied" if residual == 0 else "violated"
            status = f"{verdict} (residual {w.n(residual, tag)})"
        column = f"{statistic or entry['statistic']} {entry['label']}"
        rows = entry.get("rows") if statistic is not None else None
        if rows is not None:
            rows = _records(rows, entry.where("rows"))
            column += f" row{'s' if len(rows) > 1 else ''} {', '.join(str(r) for r in rows)}"
        parts.append(f"{_code(column)} {entry['sense']}, {status}")
    return [f"Limits (one-sided targets): {'; '.join(parts)}.", ""] if parts else []


def _benchmark_section(w: Writer, inputs: Inputs, figures: list[str]) -> None:
    document = inputs.benchmark
    best = document["best"]
    breakdown, consistency = best["score_breakdown"], best["consistency"]
    names = [parameter.name for parameter in inputs.spec.parameters.searched]
    if best["phase"] == "polish":
        # A polish point has no generation: its start, batch and role place it.
        made = (
            f"{_code(best['phase'])} start {w.n(best['start'], 'benchmark')} batch "
            f"{w.n(best['batch'], 'benchmark')} ({_code(best['role'])})"
        )
    else:
        made = f"{_code(best['phase'])} generation {w.n(best['generation'], 'benchmark')}"
    w.add(
        "## The benchmark",
        "",
        f"Best run {_code(best['key'])} (swarm seed {w.n(best['seed'], 'benchmark')}, {made}, "
        f"SubSteps {w.n(best['substeps'], 'benchmark')}): "
        f"**{best['label']}**, score {w.n(best['score'], 'benchmark')}; failed runs "
        f"{w.n(document['failed_runs']['count'], 'benchmark')}.",
        "",
        *_validation_line(document.get("validation")),
    )
    w.table(
        ["parameter", "best value"],
        [[_code(name), w.n(best["physical"][name], "benchmark")] for name in names],
    )
    if breakdown is not None:
        w.table(
            ["statistic", "weighted chi-squared"],
            [
                [_code(s["statistic"]), w.n(s["weighted_chi2"], "benchmark")]
                for s in breakdown["statistics"]
            ],
        )
        largest = breakdown["largest_abs_residual_column"]
        if largest is not None:
            w.add(
                f"Largest residual: {_code(largest['statistic'] + ' ' + largest['label'])}, "
                f"{w.n(largest['signed_residual'], 'benchmark')} sigma.",
                "",
            )
        w.table(
            [
                "column",
                "weight",
                "y",
                "target",
                "sigma_obs",
                "sigma_disc",
                "V",
                "residual",
                "weighted chi-squared",
                "floored",
            ],
            [
                [
                    _code(f"{c['statistic']} {c['label']}"),
                    w.n(c["weight"], "benchmark"),
                    w.n(c["y"], "benchmark"),
                    w.n(c["target"], "benchmark"),
                    w.n(c["sigma_obs"], "benchmark"),
                    w.n(c["sigma_disc"], "benchmark"),
                    w.n(c["variance"], "benchmark"),
                    w.n(c["residual"], "benchmark"),
                    w.n(c["weighted_chi2"], "benchmark"),
                    w.flag(c, "floored"),
                ]
                for c in breakdown["columns"]
            ],
        )
        w.add(*_limits(w, breakdown["columns"], "benchmark"))
    if consistency is not None:
        w.add(
            f"Consistency (the run's real values against the cut "
            f"{w.n(consistency['cut'], 'benchmark')}): largest I "
            f"{w.n(consistency['largest'], 'benchmark')}, second-largest I "
            f"{w.n(consistency['second_largest'], 'benchmark')}: {consistency['label']}.",
            "",
        )
    if "on_face" in best:
        on_face = best.get("on_face")
        if not isinstance(on_face, dict) or any(
            face not in ("lower", "upper", None) for face in on_face.values()
        ):
            raise ReportError(
                f"{best.where('on_face')}: {on_face!r} is not an object of lower, upper or null"
            )
        on_faces = [f"{_code(name)} ({face})" for name, face in on_face.items() if face]
        w.add(
            (
                f"On a face of the search box: {', '.join(on_faces)}."
                if on_faces
                else "No parameter of the best run is on a face of the search box."
            ),
            "",
        )
    agreement = document["agreement"]
    w.add(
        "Agreement: best scores "
        + ", ".join(w.n(v, "benchmark") for v in agreement["best_scores"])
        + f"; spread {w.n(agreement['spread'], 'benchmark')} against "
        f"{w.n(agreement['allowed'], 'benchmark')} (margin "
        f"{w.n(agreement['score_margin'], 'benchmark')} + fraction "
        f"{w.n(agreement['score_fraction'], 'benchmark')} x the lowest): the scores agree "
        f"{w.flag(agreement, 'scores_agree')}.",
        "",
    )
    verdict, null = document.get("verdict"), agreement.get("null")
    if null is not None and not isinstance(null, Record):
        raise ReportError(f"{agreement.where('null')}: {null!r} is not an object")
    if verdict is not None and null is not None:
        best_scores = _records(null["best_scores"], null.where("best_scores"))
        differ = _records(verdict["differ"], verdict.where("differ"))
        reason = verdict["vacuous_reason"]
        w.add(
            "Null control (the same rule on each search's start-batch best): best scores "
            + ", ".join(w.n(v, "benchmark") for v in best_scores)
            + f"; spread {w.n(null['spread'], 'benchmark')} against "
            f"{w.n(null['allowed'], 'benchmark')}: the null's scores agree "
            f"{w.flag(null, 'scores_agree')}. Verdict: the searches {_code(verdict['searches'])}"
            + (f" in {', '.join(_code(name) for name in differ)}" if differ else "")
            + f"; vacuous {w.flag(verdict, 'vacuous')}"
            + (f" ({reason})." if reason else "."),
            "",
        )
    settings = document["settings"]
    width, r = settings.number("width_threshold"), settings.number("r_threshold")
    constrained = _records(document["constrained"], document.where("constrained"))
    judged = (
        "the benchmark judged no parameter constrained, so no parameter's best values are compared"
        if not constrained
        else "the benchmark judged constrained " + ", ".join(_code(name) for name in constrained)
    )
    differs = (width, r) != (inputs.width_threshold, inputs.r_threshold)
    w.add(
        "Overall agreement (the scores, and the best values of every parameter the benchmark "
        f"judged constrained): {w.flag(agreement, 'agree')}. The benchmark's own classification: "
        f"constrained at a width of at most {w.n(width, 'benchmark')}, degenerate above abs r "
        f"{w.n(r, 'benchmark')}; {judged}."
        + (
            " These thresholds differ from the report's, which the parameter table above uses "
            f"({w.n(inputs.width_threshold, 'settings')} and "
            f"{w.n(inputs.r_threshold, 'settings')}), so its flags may differ from these."
            if differs
            else ""
        ),
        "",
    )
    parameters = _records(agreement["parameters"], agreement.where("parameters"))
    if parameters:
        w.table(
            [
                "constrained parameter",
                "best values (scale coordinate)",
                "spread",
                _code("interval_68_width"),
                "agree",
            ],
            [
                [
                    _code(p["name"]),
                    ", ".join(w.n(v, "benchmark") for v in p["best_scale_coordinates"]),
                    w.n(p["spread"], "benchmark"),
                    w.n(p["interval_68_width"], "benchmark"),
                    w.flag(p, "agree"),
                ]
                for p in parameters
            ],
        )
    for statistic in inputs.fit.statistics:
        name = _figure_name("benchmark", statistic.name)
        figures.append(name)
        w.add(
            f"Figure {_code('figures/' + name)}: the best run against the target, drawn from "
            "the benchmark's score breakdown above.",
            "",
        )


def _check_section(w: Writer, inputs: Inputs, figures: list[str]) -> None:
    document = inputs.check
    check = document["check"]
    w.add(
        "## The held-back check",
        "",
        f"Run {_code(document['run'])}; check definition "
        f"{_code(document['check_definition']['name'])}; chi-squared per point limit "
        f"{w.n(check['chi2_per_point_limit'], 'check')}, sigma limit "
        f"{w.n(check['sigma_limit'], 'check')}. Each matched table row is its own point.",
        "",
    )
    for statistic in check["statistics"]:
        counts = statistic["denominators"]
        passes = statistic["passes"]
        w.add(
            f"### {_code(statistic['statistic'])} (held back)",
            "",
            f"Points {w.n(counts['points'], 'check')}; masked columns "
            f"{w.n(counts['masked_columns'], 'check')}, with real data "
            f"{w.n(counts['columns_with_real_data'], 'check')}; chi-squared "
            f"{w.n(statistic['chi2'], 'check')}, per point "
            f"{w.n(statistic['chi2_per_point'], 'check')}; beyond the sigma limit "
            f"{w.n(statistic['points_beyond_sigma_limit'], 'check')}; passes "
            f"{'not judged' if passes is None else w.flag(statistic, 'passes')}.",
            "",
        )
        w.table(
            [
                "column",
                "rows",
                "y",
                "target",
                "sigma_obs",
                "sigma_disc",
                "V",
                "residual",
                "chi-squared",
                "beyond",
            ],
            [
                [
                    _code(p["label"]),
                    (
                        "—"
                        if p["rows"] is None
                        else ", ".join(w.n(r, "check") for r in _records(p["rows"], p.where()))
                    ),
                    w.n(p["y"], "check"),
                    w.n(p["target"], "check"),
                    w.n(p["sigma_obs"], "check"),
                    w.n(p["sigma_disc"], "check"),
                    w.n(p["variance"], "check"),
                    w.n(p["residual"], "check"),
                    w.n(p["chi2"], "check"),
                    w.flag(p, "beyond_sigma_limit"),
                ]
                for p in statistic["points"]
            ],
        )
        w.add(*_limits(w, statistic["points"], "check", statistic["statistic"]))
        name = _figure_name("heldback", statistic["statistic"])
        figures.append(name)
        w.add(
            f"Figure {_code('figures/' + name)}: the run against every held-back point, drawn "
            "from the check's points above.",
            "",
        )


def _confirm_section(w: Writer, inputs: Inputs) -> None:
    """The confirmation section.

    Raises:
        ReportError: If the file records a fit definition other than the report's, or a floored
            flag that is not true or false.
    """
    document = inputs.confirm
    if "fit" in document and document["fit"]["identity"] != inputs.fit.identity:
        raise ReportError(
            f"{document.where('fit')}.identity: {document['fit']['identity']!r} is not the "
            f"report's fit definition {inputs.fit.identity}"
        )
    spec_box, box = document["spec_box"], document["box"]
    scored = "scores" in document  # a file with the fit's scores and the three units
    units = (
        "Differences in the column's output units, in units of the larger noise sigma and in "
        "units of the fit's observational sigma; a column floored in either run is listed but "
        "left out of its statistic's summary."
        if scored
        else "Differences in units of the larger noise sigma."
    )
    w.add(
        "## The confirmation",
        "",
        f"The best point on tree files {w.pair([box['first_file'], box['last_file']], 'confirm')} "
        f"(volume {w.n(box['volume_mpc3_h3'], 'confirm')} {_code('(Mpc/h)^3')}) against the "
        "spec's box "
        f"{w.pair([spec_box['first_file'], spec_box['last_file']], 'confirm')} (volume "
        f"{w.n(spec_box['volume_mpc3_h3'], 'confirm')} {_code('(Mpc/h)^3')}); run "
        f"{_code(document['runs']['box']['key'])}. {units}",
        "",
    )
    if scored:
        scores = document["scores"]
        w.add(
            f"Score under the fit {_code(document['fit']['name'])}: spec box "
            f"{w.n(scores['spec_box']['total'], 'confirm')}, box "
            f"{w.n(scores['box']['total'], 'confirm')}.",
            "",
        )
    header = ["statistic", "columns", "compared"] + ["floored"] * scored
    header += ["largest abs difference (sigma)" if scored else "largest abs difference", "at"]
    largest = [("largest_abs_difference_sigma", "largest_column")]
    if scored:
        header += ["largest abs difference (output units)", "at"]
        header += ["largest abs difference (obs sigma)", "at"]
        largest += [
            ("largest_abs_difference", "largest_difference_column"),
            ("largest_abs_difference_obs_sigma", "largest_obs_sigma_column"),
        ]
    rows = []
    for s in document["statistics"]:
        row = [_code(s["statistic"]), w.n(s["columns"], "confirm"), w.n(s["compared"], "confirm")]
        if scored:
            row.append(w.n(s["floored"], "confirm"))
        for value, column in largest:
            row += [w.n(s[value], "confirm"), "—" if s[column] is None else _code(s[column])]
        rows.append(row)
    w.table(header, rows)
    header = ["column", "y (spec box)", "y (box)", "larger sigma", "difference"]
    header += ["difference (sigma)", "difference (obs sigma)", "floored"] if scored else []
    rows = []
    for c in document["columns"]:
        row = [
            _code(f"{c['statistic']} {c['label']}"),
            w.n(c["spec_box"]["y"], "confirm"),
            w.n(c["box"]["y"], "confirm"),
            w.n(c["larger_sigma"], "confirm"),
        ]
        if scored:
            row.append(w.n(c["difference"], "confirm"))
            row.append(w.n(c["difference_sigma"], "confirm"))
            row.append(w.n(c["difference_obs_sigma"], "confirm"))
            spec_floored, box_floored = c["spec_box"].flag("floored"), c["box"].flag("floored")
            row.append(_flag(spec_floored or box_floored))
        else:
            row.append(w.n(c["difference_sigma"], "confirm"))
        rows.append(row)
    w.table(header, rows)


def _sources_section(sources: Sources) -> list[str]:
    lines = [
        "## Sources",
        "",
        "| tag | file (relative to the store) | SHA-256 | what |",
        "|---|---|---|---|",
    ]
    for source in sources.listed():
        lines.append(
            f"| [{source.tag}] | {_code(sources.relative(source.tag))} | "
            f"{_code(source.sha256)} | {source.what} |"
        )
    return [*lines, ""]


@dataclass(frozen=True)
class Report:
    """What :func:`build_report` returns: the Markdown, the figure files (name to PNG bytes) and
    ``report.json``'s content."""

    markdown: str
    figures: Mapping[str, bytes]
    document: Mapping[str, Any]


def report_document(inputs: Inputs) -> dict[str, Any]:
    """``report.json``'s content: the identities the report rests on, the thresholds it was given
    and every input file with its SHA-256 (the source of the ``[settings]`` numbers)."""
    return {
        "format_version": FORMAT_VERSION,
        "spec": {"source": str(inputs.spec.source), "sha256": inputs.spec_sha256},
        "reducer_set_identity": inputs.reducer_identity,
        "fit_definition": {
            "name": inputs.fit.name,
            "source": str(inputs.fit.source),
            "identity": inputs.fit.identity,
        },
        "settings": {
            "width_threshold": inputs.width_threshold,
            "r_threshold": inputs.r_threshold,
        },
        "inputs": {
            tag: {"file": str(path), "sha256": digest}
            for tag, (path, digest) in inputs.files.items()
        },
        "note": (
            "report.md cites every number by the tag of its file; this file holds the thresholds "
            "the command was given ([settings]) and every input with its SHA-256"
        ),
    }


def _json_bytes(document: Mapping[str, Any]) -> bytes:
    return (json.dumps(document, indent=2, allow_nan=False) + "\n").encode("utf-8")


def build_report(inputs: Inputs, out: Path) -> Report:
    """The report's Markdown, figures and ``report.json`` from the loaded inputs, for the output
    directory ``out`` (see the module docstring): ``report.json`` is built first, so the
    ``[settings]`` tag resolves to its path and SHA-256.

    Raises:
        ReportError: If an input is not of the layout the report reads.
    """
    document = report_document(inputs)
    inputs.sources.add(
        "settings",
        Path(out) / REPORT_JSON,
        _json_bytes(document),
        "report.json: the thresholds this report was given and its inputs",
    )
    w = Writer(inputs.sources)
    figure_names: list[str] = []
    _inputs_section(w, inputs)
    head = len(w.lines)
    _parameters_section(w, inputs)
    if inputs.region is not None:
        _shipped_section(w, inputs)
    if inputs.sensitivity is not None:
        _sensitivity_section(w, inputs)
    if inputs.region is not None:
        _region_section(w, inputs)
    if inputs.benchmark is not None:
        _benchmark_section(w, inputs, figure_names)
    if inputs.check is not None:
        _check_section(w, inputs, figure_names)
    if inputs.confirm is not None:
        _confirm_section(w, inputs)
    w.lines[head:head] = _sources_section(inputs.sources)

    figures: dict[str, bytes] = {}

    def region_figures() -> None:
        figures["corner.png"] = render(corner_figure(inputs))

    def benchmark_figures() -> None:
        for statistic in inputs.fit.statistics:
            figure = benchmark_figure(inputs, statistic.name)
            figures[_figure_name("benchmark", statistic.name)] = render(figure)

    def check_figures() -> None:
        for statistic in inputs.check["check"]["statistics"]:
            figure = heldback_figure(inputs.spec, statistic)
            figures[_figure_name("heldback", statistic["statistic"])] = render(figure)

    if inputs.region is not None:
        region_figures()
    if inputs.benchmark is not None:
        benchmark_figures()
    if inputs.check is not None:
        check_figures()
    if inputs.region is not None:
        figure_names.insert(0, "corner.png")
    if sorted(figure_names) != sorted(figures):
        raise RuntimeError(f"figures named {figure_names}, drawn {sorted(figures)}")
    return Report(w.text(), figures, document)


# Figures.


def _new_figure(width: float, height: float):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    figure = Figure(figsize=(width, height), dpi=100)
    FigureCanvasAgg(figure)
    return figure


def render(figure: Any) -> bytes:
    """A figure's PNG bytes."""
    buffer = io.BytesIO()
    figure.savefig(buffer, format="png")
    return buffer.getvalue()


def corner_figure(inputs: Inputs):
    """The 2-D non-implausible fraction of every parameter pair (``region.npz``'s grids), the
    lower triangle of a corner plot, the first parameter of a pair on the x axis. The colour scale
    runs from 0 to the largest finite fraction of any grid, shared by every panel (to 1 when none
    is positive)."""
    names = [parameter.name for parameter in inputs.spec.parameters.searched]
    pairs = [tuple(int(v) for v in pair) for pair in inputs.region_npz["pairs"]]
    grids = np.asarray(inputs.region_npz["grid_fraction"], dtype=np.float64)
    if grids.shape[0] != len(pairs):
        raise ValueError(f"{len(pairs)} pairs but {grids.shape[0]} grids")
    finite = grids[np.isfinite(grids)]
    top = float(finite.max()) if finite.size and finite.max() > 0 else 1.0
    size = max(len(names) - 1, 1)
    figure = _new_figure(2.0 * size + 1.5, 2.0 * size + 1.0)
    axes = figure.subplots(size, size, squeeze=False)
    for ax in axes.flat:
        ax.set_visible(False)
    image = None
    for (i, j), grid in zip(pairs, grids, strict=True):
        ax = axes[j - 1][i]
        ax.set_visible(True)
        image = ax.imshow(
            grid.T,
            origin="lower",
            extent=(0, 1, 0, 1),
            vmin=0.0,
            vmax=top,
            cmap="viridis",
            aspect="auto",
        )
        if j == len(names) - 1:
            ax.set_xlabel(names[i], fontsize=7)
        if i == 0:
            ax.set_ylabel(names[j], fontsize=7)
        ax.tick_params(labelsize=6)
    if image is not None:
        figure.colorbar(image, ax=axes, shrink=0.6, label="non-implausible fraction")
    figure.suptitle("Non-implausible fraction per pair (unit coordinates)")
    return figure


def _positions(
    spec: CalibrationSpec, statistic: str, where: str = "an input"
) -> tuple[dict[str, float], str]:
    """Each column label's x position (the bin's centre, or the snapshot's redshift) and the axis
    label.

    Raises:
        ReportError: If ``statistic`` (named by ``where``) is not one of the spec's.
    """
    definition = next((s for s in spec.statistics if s.name == statistic), None)
    if definition is None:
        raise ReportError(f"{where}: statistic {statistic!r} is not one of the spec's")
    redshift = dict(zip(definition.snapshots, definition.redshifts, strict=True))
    positions, kind = {}, "bin centre"
    for column in target_columns(definition):
        if column.centre is not None:
            positions[column.label] = float(column.centre)
        else:
            positions[column.label] = float(redshift[column.snapshot])
            kind = "redshift"
    return positions, kind


def _at(positions: Mapping[str, float], label: Any, where: str) -> float:
    """A column label's x position.

    Raises:
        ReportError: If the label is not one of the statistic's columns.
    """
    if label not in positions:
        raise ReportError(f"{where}: column {label!r} is not one of the statistic's")
    return positions[label]


def _sd(variance: Any) -> float:
    return math.sqrt(variance) if _is_number(variance) and variance >= 0 else 0.0


def _error(value: Any) -> float:
    """An error bar's half-length: a finite non-negative number, else no bar (0)."""
    ok = _is_number(value) and math.isfinite(value) and value >= 0
    return float(value) if ok else 0.0


def _y(value: Any) -> float:
    return float(value) if _is_number(value) else math.nan


def benchmark_figure(inputs: Inputs, statistic: str):
    """One fitted statistic: the benchmark's best run (its value with the noise sigma) against the
    target (with its observed sigma) at every masked column, and, unfilled, at the statistic's
    unmasked columns with a target (information, never scored)."""
    breakdown = inputs.benchmark["best"]["score_breakdown"]
    where = str(inputs.files["benchmark"][0])
    positions, axis = _positions(inputs.spec, statistic, where)
    figure = _new_figure(6.4, 4.2)
    ax = figure.subplots()
    columns = (
        []
        if breakdown is None
        else [c for c in breakdown["columns"] if c["statistic"] == statistic]
    )
    unmasked = (
        []
        if breakdown is None
        else [c for c in breakdown["unmasked_information"] if c["statistic"] == statistic]
    )
    if unmasked:
        x = [_at(positions, c["label"], where) for c in unmasked]
        ax.errorbar(
            x,
            [_y(c["target"]) for c in unmasked],
            yerr=[_error(c["sigma_obs"]) for c in unmasked],
            fmt="s",
            mfc="none",
            color="0.5",
            label="target, unmasked",
        )
        ax.plot(
            x,
            [_y(c["y"]) for c in unmasked],
            "o",
            mfc="none",
            color="C0",
            label="best run, unmasked",
        )
    if columns:
        x = [_at(positions, c["label"], where) for c in columns]
        ax.errorbar(
            x,
            [_y(c["target"]) for c in columns],
            yerr=[_error(c["sigma_obs"]) for c in columns],
            fmt="s",
            color="k",
            label="target (sigma_obs)",
        )
        ax.errorbar(
            x,
            [_y(c["y"]) for c in columns],
            yerr=[_sd(c["variance"]) for c in columns],
            fmt="o",
            color="C0",
            label="best run (noise sigma)",
        )
    ax.set_xlabel(axis)
    ax.set_ylabel(f"{statistic} (output space)")
    ax.set_title(f"{statistic}: benchmark best run against the target")
    ax.legend(fontsize=7)
    return figure


def heldback_figure(spec: CalibrationSpec, statistic: Mapping[str, Any]):
    """One held-back statistic of a check: the run's value (with its noise sigma) at each column
    and every observed point, each matched table row its own point (offset slightly along x so
    rows of one column stay apart), the points sharing one legend entry."""
    name = statistic["statistic"]
    where = str(getattr(statistic, "path", "the check"))
    positions, axis = _positions(spec, name, where)
    figure = _new_figure(6.4, 4.2)
    ax = figure.subplots()
    points = _records(statistic["points"], f"{where}: points")
    span = (max(positions.values()) - min(positions.values())) or 1.0
    by_label: dict[str, list[Mapping[str, Any]]] = {}
    for point in points:
        by_label.setdefault(point["label"], []).append(point)
    first = True
    for label, group in by_label.items():
        for k, point in enumerate(group):
            offset = 0.01 * span * (k - (len(group) - 1) / 2.0)
            ax.errorbar(
                [_at(positions, label, where) + offset],
                [_y(point["target"])],
                yerr=[_error(point["sigma_obs"])],
                fmt="D",
                color="C3",
                label="held back: every matched row" if first else "_held back",
            )
            first = False
    model = [(_at(positions, label, where), group[0]) for label, group in by_label.items()]
    ax.errorbar(
        [x for x, _ in model],
        [_y(p["y"]) for _, p in model],
        yerr=[_sd(p["variance"]) for _, p in model],
        fmt="o",
        color="C0",
        label="run (noise sigma)",
    )
    ax.set_xlabel(axis)
    ax.set_ylabel(f"{name} (output space)")
    ax.set_title(f"{name}: held back, every matched row its own point")
    ax.legend(fontsize=6)
    return figure


# The command.


def write_report(out: Path, report: Report) -> Path:
    """Create ``out`` (refused when it exists) and write the figures, ``report.json`` and
    ``report.md``; return ``report.md``'s path.

    Raises:
        ReportError: If ``out`` exists.
    """
    out = Path(out)
    try:
        out.mkdir(parents=True, exist_ok=False)
    except FileExistsError as exc:
        raise ReportError(f"{out}: exists; a report is never written over another") from exc
    (out / FIGURES).mkdir()
    for name, data in report.figures.items():
        (out / FIGURES / name).write_bytes(data)
    (out / REPORT_JSON).write_bytes(_json_bytes(report.document))
    (out / REPORT_MD).write_bytes(report.markdown.encode("utf-8"))
    return out / REPORT_MD


def report_command(
    spec_path: Path,
    repo_root: Path,
    fit_path: Path,
    *,
    out: Path,
    sensitivity: Path | None = None,
    region: Path | None = None,
    benchmark: Path | None = None,
    check: Path | None = None,
    confirm: Path | None = None,
    width_threshold: float = DEFAULT_WIDTH_THRESHOLD,
    report: Callable[[str], None] = print,
) -> int:
    """Run ``report``: read and check the stored outputs, build the report and write it to
    ``out`` (see the module docstring). Returns 0.

    Raises:
        ReportError: For every refusal of the module docstring (exit 1).
        CalibrationSpecError, FitDefinitionError, ExtensionError, MetadataError,
        StoreLockedError: As :func:`load_inputs` (exit 1).
    """
    out = Path(out)
    if out.exists():
        raise ReportError(f"{out}: exists; a report is never written over another")
    inputs = load_inputs(
        spec_path,
        repo_root,
        fit_path,
        sensitivity=sensitivity,
        region=region,
        benchmark=benchmark,
        check=check,
        confirm=confirm,
        width_threshold=width_threshold,
        out=out,
    )
    built = build_report(inputs, out)
    path = write_report(out, built)
    report(f"wrote {path}, {out / REPORT_JSON} and {len(built.figures)} figures:")
    for name in sorted(built.figures):
        report(f"  {out / FIGURES / name}")
    return 0
