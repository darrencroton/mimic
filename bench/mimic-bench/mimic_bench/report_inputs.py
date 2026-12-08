"""The inputs a report reads, read and checked once: also :mod:`mimic_bench.compare`'s and
``plant score``'s reader of a calibration's stored outputs.

:func:`load_inputs` loads the calibration spec and a fit definition and reads any stored outputs
given (a sensitivity analysis, a region directory with its posterior, a benchmark, a check, a
confirmation). The region and posterior files are read and checked by
:func:`mimic_bench.region.read_region_directory` and :func:`mimic_bench.posterior.read_posterior`.

Refusals (:class:`ReportError`, exit 1) come before anything is written. Every field of an input is
read through :class:`Record`, so a missing field or a value that is not a number or a flag where a
reader reads one is a refusal. Inputs are refused when their identities do not match the spec and
the fit definition (the spec file's SHA-256, the fit definition's identity, the spec's current
reducer-set identity and searched parameters, as each file records them) and when they do not
belong together: a benchmark of another region, posterior or emulator than the region given; a
sensitivity analysis that is not under ``<store>/emulators/<id>/`` of the emulator it records, or is
of another emulator than the region's or the benchmark's, or of other inputs; a check of another
run than the benchmark's best; a confirmation without ``--benchmark`` or of another benchmark file
or best run. An ``--out`` that exists or lies inside the store is refused (:func:`check_out`)
because the store's files are written holding its lock and the caller writes without it, and an
output is never written over another (another file may cite it).

Every source file is registered under a tag (:class:`Sources`), by which the report cites each
number. The store lock is not taken (see :mod:`mimic_bench.report`).
"""

from __future__ import annotations

import io
import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
from mimic_bench.benchmark_base import read_benchmark_file
from mimic_bench.calibration_spec import CalibrationSpec, load_calibration_spec
from mimic_bench.fit_definition import FitDefinition, load_fit_definition
from mimic_bench.multi_emulator import EMULATORS
from mimic_bench.posterior import POSTERIOR_JSON, POSTERIOR_NPZ, Summary, read_posterior
from mimic_bench.provenance import sha256_bytes
from mimic_bench.reduction import reducer_set_identity
from mimic_bench.region import REGION_JSON, REGION_NPZ, read_region_directory
from mimic_bench.statistics import StatisticError, load_mimic_helpers
from mimic_bench.store_files import field_at, is_or_inside, read_json_object
from mimic_bench.training import input_names

DEFAULT_WIDTH_THRESHOLD = 0.70
"""A parameter is constrained when its 90% width, as a fraction of its range, is at most this."""

DEFAULT_R_THRESHOLD = 0.5
"""A parameter is degenerate when ``|r|`` with another parameter exceeds this."""

LEVELS = (0.68, 0.90)
"""The posterior interval levels the parameter table shows."""

TAG_PATTERN = re.compile(r"\[([a-z][a-z0-9.-]*)\]")
"""A source tag as it follows a number: ``[region]``, ``[region.npz]``."""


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
    """A JSON object read from an input file, whose missing field raises :class:`ReportError`.

    Nested objects and arrays come back as :class:`Record` and :class:`RecordList`, so every field
    access on an input is checked and nothing else.
    """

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
        if not is_numeric(value):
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


# Sources and citations.


@dataclass(frozen=True)
class Source:
    """One file numbers are cited from; ``sha256`` is that of the bytes read."""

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


def is_numeric(value: Any) -> bool:
    """A number of JSON or NumPy, finite or not; a boolean is not one."""
    return isinstance(value, (int, float, np.integer, np.floating)) and not isinstance(value, bool)


# Reading the inputs.


def _read(path: Path, what: str) -> bytes:
    try:
        return Path(path).read_bytes()
    except OSError as exc:
        raise ReportError(f"{path}: cannot read the {what} ({exc.strerror})") from exc


def _read_json(path: Path, what: str) -> tuple[Record, bytes]:
    document, data = read_json_object(path, what, ReportError)
    return Record(document, Path(path)), data


def _expect(path: Path, what: str, recorded: Any, expected: Any, against: str) -> None:
    if recorded != expected:
        raise ReportError(f"{path}: records {what} {recorded!r}, not {expected!r} ({against})")


@dataclass
class Inputs:
    """The loaded and checked inputs."""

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
    if not is_numeric(value) or not (math.isfinite(value) and 0.0 < value <= 1.0):
        raise ReportError(f"--width-threshold {value!r} is not a number in (0, 1]")
    return float(value)


def check_out(out: Path, store: Path, what: str = "report") -> None:
    """Refuse an ``--out`` that exists or is or lies inside the store, compared as directories
    (:func:`~mimic_bench.store_files.is_or_inside`): the store's files are the commands' own,
    written holding its lock, and ``what`` (the report, say) is written without it.

    Raises:
        ReportError: Naming the directory.
    """
    if out.exists():
        raise ReportError(f"{out}: exists; a {what} is never written over another")
    if is_or_inside(out, store):
        raise ReportError(
            f"{out}: inside the store {store.resolve()}; write the {what} outside the store"
        )


def _current_reducer_identity(spec: CalibrationSpec) -> str:
    try:
        return reducer_set_identity(spec, load_mimic_helpers(spec.repo_root))
    except StatisticError as exc:
        raise ReportError(str(exc)) from exc


def _check_common(inputs: Inputs, path: Path, document: Mapping[str, Any], *, fit: bool) -> None:
    """The spec file's SHA-256, the reducer-set identity and (with ``fit``) the fit identity."""
    spec_where = f"the spec file {inputs.spec.source}"
    _expect(
        path,
        "spec SHA-256",
        field_at(document, "spec.sha256", path, ReportError),
        inputs.spec_sha256,
        spec_where,
    )
    _expect(
        path,
        "reducer set",
        field_at(document, "reducer_set_identity", path, ReportError),
        inputs.reducer_identity,
        "the spec's current reducer-set identity",
    )
    if fit:
        _expect(
            path,
            "fit definition",
            field_at(document, "fit_definition.identity", path, ReportError),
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
        field_at(region.document, "npz.sha256", path, ReportError),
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
        field_at(document, "reducer_set_identity", path, ReportError),
        inputs.reducer_identity,
        "the spec's current reducer-set identity",
    )
    free = list(input_names(inputs.spec))
    recorded = field_at(document, "free_inputs", path, ReportError)
    conditioned = list(field_at(document, "conditioned", path, ReportError))
    if sorted([*recorded, *conditioned]) != sorted(free):
        raise ReportError(
            f"{path}: the analysis's inputs {recorded + conditioned} are not the " f"spec's {free}"
        )
    emulator = field_at(document, "emulator", path, ReportError)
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
            field_at(document, "region.sha256", path, ReportError),
            region_tag[1],
            f"the SHA-256 of {region_tag[0]}",
        )
        _expect(
            path,
            "posterior SHA-256",
            field_at(document, "posterior.sha256", path, ReportError),
            posterior_tag[1],
            f"the SHA-256 of {posterior_tag[0]}",
        )
        _expect(
            path,
            "emulator",
            field_at(document, "emulator", path, ReportError),
            inputs.region["emulator"],
            "the region's emulator",
        )
    inputs.register("benchmark", path, data, "benchmark.json: the swarms' best run (benchmark)")
    inputs.benchmark = document


def _load_check(inputs: Inputs, path: Path) -> None:
    document, data = _read_json(path, "check record")
    _check_common(inputs, path, document, fit=False)
    run = field_at(document, "run", path, ReportError)
    if inputs.benchmark is not None:
        _expect(path, "run", run, inputs.benchmark["best"]["key"], "the benchmark's best run")
    field_at(document, "check.statistics", path, ReportError)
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
        field_at(document, "spec.sha256", path, ReportError),
        inputs.spec_sha256,
        f"the spec file {inputs.spec.source}",
    )
    benchmark_path, benchmark_sha256 = inputs.files["benchmark"]
    _expect(
        path,
        "benchmark SHA-256",
        field_at(document, "benchmark.sha256", path, ReportError),
        benchmark_sha256,
        f"the SHA-256 of {benchmark_path}",
    )
    _expect(
        path,
        "spec-box run",
        field_at(document, "runs.spec_box.key", path, ReportError),
        inputs.benchmark["best"]["key"],
        "the benchmark's best run",
    )
    _expect(
        path,
        "spec-box reducer set",
        field_at(document, "runs.spec_box.reducer_set_identity", path, ReportError),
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
    out_what: str = "report",
) -> Inputs:
    """Load the spec and fit definition, then read and check every stored output given, without
    the store lock (see the module docstring); ``out``, when given, is checked first
    (:func:`check_out`, naming ``out_what``).

    Raises:
        ReportError: For every refusal of the module docstring.
        CalibrationSpecError, FitDefinitionError, ExtensionError, MetadataError: As the spec and
            fit definition are loaded.
    """
    width_threshold = check_width_threshold(width_threshold)
    spec = load_calibration_spec(Path(spec_path), Path(repo_root))
    fit = load_fit_definition(Path(fit_path), spec)
    if not Path(spec.store).is_dir():
        raise ReportError(f"store {spec.store} does not exist")
    if out is not None:
        check_out(Path(out), Path(spec.store), out_what)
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
