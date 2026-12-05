"""What the benchmark modules share: the errors, the file names and format versions, the defaults and the helpers more than one of them uses."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Mapping, Sequence

from mimic_bench.calibration_spec import CalibrationSpec
from mimic_bench.polish import MAX_ITERATIONS, MAX_ITERATIONS_LIMIT, MAX_RUNS
from mimic_bench.posterior import (
    ParameterClass,
    PosteriorRecord,
    Summary,
    classify,
    searched_summary,
)
from mimic_bench.provenance import sha256_bytes
from mimic_bench.training import VARIANCE_FLOOR

FORMAT_VERSION = 1
"""The version of the layouts of ``check.json`` and a confirmation (``confirm-<h>.json``)."""

BENCHMARK_FORMAT_VERSION = 3
"""The version of the ``benchmark.json`` layout the benchmark writes: 2 added each search's polish
record and each evaluation's ``phase``; 3 polishes several starts per search with the trust-region
regression polish, so its settings record the search's and the polish's settings in place of the
polish iterations, each search records its polish starts, its polishes and where its best came
from, and each evaluation (the best included) its ``start``, ``batch`` and ``role``, a polish
point's ``generation`` null."""

BENCHMARKS = "benchmarks"
BENCHMARK_JSON = "benchmark.json"

CONSISTENT = "consistent"
OUTSIDE = "best attainable, outside the region"
"""A run's consistency labels (:func:`consistency`)."""

DEFAULT_GENERATIONS = 12
"""Batches of a swarm, the start batch counted as the first."""

MAX_GENERATIONS = 99
"""The most batches a swarm may have (its sets number them with two digits)."""

DEFAULT_SEEDS = (1, 2, 3)
"""The three searches' seeds."""

SEED_MAX = 9_999_999_999
"""The largest search seed (ten digits, so a set name stays within the store's pattern)."""

DEFAULT_SCORE_MARGIN = 2.0
DEFAULT_SCORE_FRACTION = 0.05
"""The best scores agree when their spread is at most ``margin + fraction x`` the lowest."""

DEFAULT_WIDTH_THRESHOLD = 0.70
DEFAULT_R_THRESHOLD = 0.5
"""The thresholds :func:`mimic_bench.posterior.classify` flags parameters with (D4 item 6(a))."""

AGREEMENT_LEVEL = 0.68
"""The posterior interval a constrained parameter's best values are compared with."""

SET_PREFIX = "sw"
"""The prefix of a search's proposed sets."""

MAX_POLISH_ITERATIONS = MAX_ITERATIONS_LIMIT
"""The most iterations a polish may be given (``--polish-max-iterations``): ``N`` iterations store
at most ``1 + 2N`` batches, numbered with two digits (``-p01`` to ``-p99``), so ``1 + 2N <= 99``."""

DEFAULT_POLISH_MAX_ITERATIONS = MAX_ITERATIONS
"""Each polish's iterations cap by default (:data:`mimic_bench.polish.MAX_ITERATIONS`)."""

DEFAULT_POLISH_MAX_RUNS = MAX_RUNS
"""Each polish's runs cap by default (:data:`mimic_bench.polish.MAX_RUNS`)."""

SWARM, POLISH = "swarm", "polish"
"""An evaluation's ``phase``: a swarm generation's or a polish's."""

LOCKSTEP = "lockstep"
ONE_AFTER_ANOTHER = "one after another"
SCHEDULES = (LOCKSTEP, ONE_AFTER_ANOTHER)
"""How :func:`run_searches` groups the searches' batches into rounds: every unstopped search's next
batches in one round (the benchmark's), or each search's alone, one search after another. The
records are the same either way."""

SCORE_NOTE = (
    "score = sum over the fit's masked columns of weight x (y - z)^2 / (sigma_obs^2 + "
    "sigma_disc^2 + V), V the run's own noise variance from its column transform floored at "
    f"{VARIANCE_FLOOR:g} as in training; a column without a run value takes its count-floored "
    "value (count floored at 1) when its transform gives one, otherwise it scores +inf"
)

CHECKS = "checks"
CHECK_JSON = "check.json"

DEFAULT_CHECK_CHI2_PER_POINT = 1.5
DEFAULT_CHECK_SIGMA = 3.0
"""D4's benchmark thresholds for a held-back check, which the ``check`` command passes to
:func:`check`: chi^2 per point at most 1.5 and no point beyond 3 sigma."""

RUN_KEY_PATTERN = re.compile(r"[0-9a-f]{64}")
"""A run key: 64 lowercase hex digits."""

CHECK_NOTE = (
    "per held-back point p of column k: r = (y_k - z_p) / sqrt(sigma_p^2 + sigma_disc^2 + V_k), "
    "chi2 = r^2, V_k the run's own noise variance from its column transform floored at "
    f"{VARIANCE_FLOOR:g} as in training; a column without a run value takes its count-floored "
    "value when its transform gives one, otherwise its points have chi2 +inf and count as beyond "
    "the sigma limit; each matched table row is its own point, rows never combined"
)

CHECK_MANIFEST_NOTE = (
    "checks/ is outside the store's manifest (runs/ and designs/); this file records the SHA-256 "
    "of the spec and check-definition files"
)

MANIFEST_NOTE = (
    "benchmarks/ is outside the store's manifest (runs/ and designs/); this file records the "
    "SHA-256 of the spec, fit-definition, region, posterior and draws files"
)


class BenchmarkError(ValueError):
    """A benchmark that cannot be made as asked: settings out of range, a region directory without
    the posterior files, a region or posterior that is not of the fit definition, emulator or spec
    given, or an altered posterior. A refused input (exit 1)."""


class BenchmarkInterrupted(RuntimeError):
    """SIGINT or SIGTERM halted a round's runs: the benchmark stops (exit 2) and
    ``benchmark.json`` is not written; the sets stored and runs made so far remain in the store
    and are reused by a rerun."""


class BenchmarkStopped(RuntimeError):
    """A round stopped (exit 2 once a set is stored): a refusal of the store or a reader (a store
    locked by another command between rounds, a stored set that differs from the one recomputed
    now, a training refusal) or a fatal error of the run (an input changed, a commit or version
    mismatch). ``benchmark.json`` is not written; the sets stored and runs made so far remain and
    are reused.

    Attributes:
        stored: How many sets the benchmark had stored before the stop (0 when it stopped at its
            first round, or after the searches).
    """

    def __init__(self, message: str, stored: int = 0) -> None:
        super().__init__(message)
        self.stored = stored


def default_size(dimension: int) -> int:
    """The default swarm size, ``ceil(10 + 2 sqrt(D))`` (18 for D = 13)."""
    return int(math.ceil(10.0 + 2.0 * math.sqrt(dimension)))


def number(value: float) -> float | None:
    """A float for JSON: None for NaN or an infinity."""
    return float(value) if math.isfinite(value) else None


def read_bytes(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError as exc:
        raise BenchmarkError(f"{path}: unreadable ({exc.strerror})") from exc


def unit_bound(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BenchmarkError(f"{where}: {value!r} is not a unit coordinate")
    if not (math.isfinite(value) and 0.0 <= value <= 1.0):
        raise BenchmarkError(f"{where}: {value!r} is not a unit coordinate in [0, 1]")
    return float(value)


def posterior_classes(
    posterior: PosteriorRecord,
    parameters: Sequence[Any],
    width_threshold: float,
    r_threshold: float,
) -> tuple[Summary, tuple[ParameterClass, ...]]:
    """The searched parameters' summary and classification (:func:`mimic_bench.posterior.classify`)
    the agreement rests on: the summary ``posterior.json`` records over the whole retained chain
    (:attr:`~mimic_bench.posterior.PosteriorRecord.summary`) without the inert coordinate's row
    (:func:`~mimic_bench.posterior.searched_summary`), so the inert coordinate is neither
    classified nor counted in a searched parameter's ``|r|``, as the report classifies them.

    Raises:
        BenchmarkError: If its rows are not ``parameters``, by name and in their order.
        PosteriorError: If the summary has no 90% interval.
    """
    summary = searched_summary(posterior.summary)
    names = tuple(parameter.name for parameter in parameters)
    if summary.names != names:
        raise BenchmarkError(
            f"{posterior.path}: summary rows {list(summary.names)}, not the searched parameters "
            f"{list(names)}"
        )
    return summary, classify(summary, width_threshold, r_threshold)


def file_sha256(path: Path) -> str:
    return sha256_bytes(read_bytes(Path(path)))


def benchmark_directory(store: Path, fit_identity: str, settings: str) -> Path:
    """``<store>/benchmarks/<fit id>-<settings hash>``."""
    return Path(store) / BENCHMARKS / f"{fit_identity}-{settings}"


def read_benchmark_file(
    path: Path, spec: CalibrationSpec, *, error: type[Exception] = BenchmarkError
) -> tuple[dict[str, Any], bytes]:
    """The one reader of a ``benchmark.json``: its document and the bytes it was read from.

    Raises:
        error: If the file is unreadable, not a JSON object, not of layout
            :data:`BENCHMARK_FORMAT_VERSION` (an int, not a bool or a string), written for another
            spec file (``spec.sha256``) or another set of searched parameters (``searched``), or
            records no best run key (``best.key``, 64 lowercase hex digits). The message names the
            field at fault.
    """
    path = Path(path)
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise error(f"{path}: unreadable ({exc.strerror})") from exc
    try:
        document = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise error(f"{path}: not a benchmark.json ({exc})") from exc
    if not isinstance(document, dict):
        raise error(f"{path}: not a benchmark.json (not a JSON object)")
    version = document.get("format_version")
    if type(version) is not int or version != BENCHMARK_FORMAT_VERSION:
        raise error(
            f"{path}: format_version {version!r}, not {BENCHMARK_FORMAT_VERSION} (the "
            "benchmark.json layout its readers accept)"
        )
    recorded = document.get("spec")
    spec_sha256 = file_sha256(spec.source)
    if not isinstance(recorded, dict) or recorded.get("sha256") != spec_sha256:
        raise error(
            f"{path}: spec.sha256 is not that of {spec.source} ({spec_sha256}): the benchmark was "
            "written for another spec file"
        )
    names = [parameter.name for parameter in spec.parameters.searched]
    if document.get("searched") != names:
        raise error(f"{path}: searched {document.get('searched')!r}, the spec's {names}")
    best = document.get("best")
    key = best.get("key") if isinstance(best, dict) else None
    if not isinstance(key, str) or not RUN_KEY_PATTERN.fullmatch(key):
        raise error(f"{path}: best.key records no run key")
    return document, data


def differences(existing: bytes, document: Mapping[str, Any], fields) -> list[str]:
    """The top-level fields in which a written file differs from ``document``, the path
    ``fields`` (``(section, field)`` pairs) ignored."""
    try:
        written = json.loads(existing.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return ["the whole file (not JSON)"]

    def stripped(value: Any) -> Any:
        if not isinstance(value, dict):
            return value
        value = dict(value)
        for section, field in fields:
            if isinstance(value.get(section), dict):
                value[section] = {k: v for k, v in value[section].items() if k != field}
        return value

    old, new = stripped(written), stripped(json.loads(json.dumps(document)))
    if not isinstance(old, dict):
        return ["the whole file (not a JSON object)"]
    return sorted(key for key in set(old) | set(new) if old.get(key) != new.get(key))
