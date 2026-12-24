"""``predict``: the band an emulator predicts for the statistics over a region's posterior and,
with ``--confirm K``, that band tested against K real runs, judging nothing. Usage and exit
statuses: ``README.md``, *Commands*.

The draws are ``--draws`` distinct rows of the stored chain chosen by ``default_rng(--seed)``; the
region's own emulator, checked current, is evaluated at them. Per supported column and posterior
level the parameter band is the quantiles of the emulator mean over the draws and the predictive
band those of the equal-weight mixture of ``N(mu_i, var_emu_i + nugget)``, found by bisection on its
CDF. With ``--confirm K`` the first K draws become the proposed set ``pr-<h>``, run through
:func:`mimic_bench.store.run_round`. Each (run, column) pair is judged by its probability integral
transform (PIT) in the mixture with the run's own counting variance added to every component, and
by ``z``, with run-clustered ratio intervals
(:func:`mimic_bench.validation.clustered_ratio_interval`). The reported bands leave the run's noise
out (they are bands of the emulator's prediction); the rate is judged against the band the run
could land in, which includes it. A rate from fewer than :data:`MIN_RATE_RUNS` runs is printed with
its interval marked unreliable.

``predict-<h>.json`` (``format_version`` 1) is written once into the region directory, under the
store lock, and never replaced: the same bytes, tables included, are left unchanged; a file an
earlier writer wrote without :data:`UNCOMPARED_FIELDS` and equal to the output without them is left
unchanged, with its tables; any other is refused. ``predict-<h>.md`` beside it holds the
same numbers as tables. ``h`` hashes the statistics as requested, the draws, seed, K, the region's
and posterior's SHA-256 and the emulator identity.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np
from mimic_bench.benchmark_base import differences
from mimic_bench.calibration_spec import CalibrationSpec, load_calibration_spec
from mimic_bench.component_contracts import canonical_json
from mimic_bench.design import SobolDesign, proposed_design, resolve_mapping
from mimic_bench.extensions import ExtensionError
from mimic_bench.fit_definition import load_fit_definition
from mimic_bench.multi_emulator import MultiEmulator, Prediction, load_emulator
from mimic_bench.posterior import PosteriorRecord, read_posterior, settling_shortfall
from mimic_bench.reduction import reducer_set_identity
from mimic_bench.region import (
    REGIONS,
    check_trained_inputs,
    emulator_training,
    read_region_directory,
)
from mimic_bench.searches import check_region_substeps, drawn_substeps
from mimic_bench.sensitivity import statistic_infos
from mimic_bench.store import EXIT_OK, RUN_TIMEOUT_S, RoundSet, check_run_arguments, run_round
from mimic_bench.store_files import StoreError, StoreLock, StoreLockedError, number, write_atomic
from mimic_bench.store_inputs import INPUTS_HASH_CACHE, prepare_inputs
from mimic_bench.training import VARIANCE_FLOOR, TrainingData, TrainingError, run_columns
from mimic_bench.validation import clustered_ratio_interval
from scipy.special import ndtr

FORMAT_VERSION = 1
UNCOMPARED_FIELDS = (("convergence", "draws_short"), ("convergence", "settled"))
"""The fields of ``predict-<h>.json`` (paths of keys) a rerun over a file that lacks one of them is
compared without: two copied from the posterior's ``convergence`` block, which a file written
before they were recorded lacks. A file that holds them is compared byte for byte."""
PREDICT_JSON_PREFIX = "predict-"
"""``<store>/regions/<region directory>/predict-<h>.json``."""

PREDICT_SET_PREFIX = "pr"
"""The prefix of the confirmation's proposed set, ``pr-<h>``."""

DEFAULT_DRAWS = 4000
INERT_SEED = 0
"""The seed of the proposed set's inert coordinate (it reaches no run file, so no run key)."""

CENTRAL = 0.90
"""The central level whose coverage a confirmation states."""

Z_NOMINAL = 0.9545
"""The share of a normal inside ``|z| < 2``, as rounded for the statement."""

MIN_RATE_RUNS = 20
"""The fewest runs a rate's cluster interval is printed as reliable for: with fewer, the interval
excludes the true rate of an honest band far more often than 5% of the time."""

BISECTIONS = 64
"""Halvings of a mixture quantile's bracket: far below one double's resolution."""

BRACKET_SD = 10.0
"""The bracket is every draw's mean plus or minus this many sd (a CDF is below 1e-23 outside)."""

PREDICT_NOTE = (
    "bands and medians are in the statistic's stored output space, named by the column's unit "
    "(the space the emulator is trained in, not the physical value); parameter band: quantiles of "
    "the emulator mean over the draws; predictive band and median: quantiles of the equal-weight "
    "mixture of N(mu_i, var_emu_i + nugget), which leaves out a run's own noise; pit: the CDF at a "
    "run's value of the mixture of N(mu_i, var_emu_i + nugget + V_run), which includes it; "
    f"inside: pit in the central {CENTRAL:g}, so the rate is judged against a band with the run's "
    "noise; z = (y - mu_i) / sqrt(var_emu_i + nugget + V_run) at the pair's own draw i; nothing "
    "is judged"
)


class PredictError(ValueError):
    """A prediction that cannot be made as asked (a refused input, exit 1)."""


def mixture_quantiles(
    mean: np.ndarray, variance: np.ndarray, probabilities: Sequence[float]
) -> np.ndarray:
    """The quantiles of the equal-weight mixture of ``N(mean_i, variance_i)`` at
    ``probabilities`` (each in [0.5e-6, 1 - 0.5e-6]), by bisection on the mixture CDF."""
    sd = np.sqrt(variance)
    target = np.asarray(probabilities, dtype=np.float64)
    low = np.full(target.shape, float(np.min(mean - BRACKET_SD * sd)))
    high = np.full(target.shape, float(np.max(mean + BRACKET_SD * sd)))
    for _ in range(BISECTIONS):
        middle = 0.5 * (low + high)
        below = ndtr((middle[:, None] - mean) / sd).mean(axis=1) < target
        low, high = np.where(below, middle, low), np.where(below, high, middle)
    return 0.5 * (low + high)


def mixture_pit(value: float, mean: np.ndarray, variance: np.ndarray) -> float:
    """The mixture's CDF at ``value``: the mean of ``ndtr((value - mean_i) / sd_i)``."""
    return float(np.mean(ndtr((value - mean) / np.sqrt(variance))))


def band_entries(prediction: Prediction, levels: Sequence[float]) -> list[dict[str, Any]]:
    """Per column of ``prediction``, its predictive median and its central parameter and predictive
    band ``[low, high]`` at each level:
    ``{statistic, label, median, bands: [{level, parameter, predictive}]}``."""
    tails = [(1.0 - level) / 2.0 for level in levels]
    probabilities = [p for tail in tails for p in (tail, 1.0 - tail)]
    entries = []
    for k, column in enumerate(prediction.columns):
        mean = prediction.mean[:, k]
        variance = prediction.var_emu[:, k] + prediction.nugget[k]
        parameter = np.quantile(mean, probabilities).reshape(-1, 2)
        predictive = mixture_quantiles(mean, variance, probabilities).reshape(-1, 2)
        bands = [
            {
                "level": level,
                "parameter": parameter[i].tolist(),
                "predictive": predictive[i].tolist(),
            }
            for i, level in enumerate(levels)
        ]
        median = float(mixture_quantiles(mean, variance, [0.5])[0])
        entries.append(
            {"statistic": column.statistic, "label": column.label, "median": median, "bands": bands}
        )
    return entries


def clustered_rate(flags: Sequence[bool], runs: Sequence[str], nominal: float) -> dict[str, Any]:
    """The fraction of ``flags`` set, against ``nominal``, with its run-clustered ratio interval
    (the pairs of one run key are one cluster; None below two runs)."""
    counted: dict[str, list[int]] = {}
    for flag, run in zip(flags, runs, strict=True):
        entry = counted.setdefault(run, [0, 0])
        entry[0] += int(flag)
        entry[1] += 1
    rate, interval = clustered_ratio_interval(
        [c for c, _ in counted.values()], [n for _, n in counted.values()]
    )
    return {
        "nominal": nominal,
        "observed": number(rate),
        "interval": None if interval is None else list(interval),
        "pairs": len(flags),
        "runs": len(counted),
    }


def judge_pairs(
    prediction: Prediction,
    keys: Sequence[str],
    values: Mapping[str, Mapping[tuple[str, str], tuple[float, float]]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Each (row, column) pair of the confirmation judged: row ``j`` ran ``keys[j]`` at draw ``j``,
    and ``values[key][(statistic, label)] = (y, V_run)``. A pair's ``pit`` is taken in the mixture
    with its ``V_run`` added to every component's variance (the run's own noise is part of what the
    band is judged against). Returns the pairs and, apart, the pairs whose run has no value, which
    are never judged."""
    tail = (1.0 - CENTRAL) / 2.0
    variance = prediction.var_emu + prediction.nugget
    pairs, missing = [], []
    for k, column in enumerate(prediction.columns):
        for j, key in enumerate(keys):
            where = {"row": j, "run": key, "statistic": column.statistic, "label": column.label}
            found = values[key].get((column.statistic, column.label))
            if found is None:
                missing.append(where)
                continue
            y, noise = found
            pit = mixture_pit(y, prediction.mean[:, k], variance[:, k] + noise)
            z = (y - prediction.mean[j, k]) / math.sqrt(variance[j, k] + noise)
            pairs.append(
                {
                    **where,
                    "y": y,
                    "variance": noise,
                    "pit": pit,
                    "inside": bool(tail <= pit <= 1.0 - tail),
                    "z": z,
                    "z_inside": bool(abs(z) < 2.0),
                }
            )
    return pairs, missing


def statistic_rates(pairs: Sequence[Mapping[str, Any]], names: Sequence[str]) -> list[dict]:
    """Per statistic, the clustered rates of its pairs inside the band and with ``|z| < 2``."""
    rows = []
    for name in names:
        mine = [pair for pair in pairs if pair["statistic"] == name]
        runs = [pair["run"] for pair in mine]
        rows.append(
            {
                "statistic": name,
                "inside": clustered_rate([p["inside"] for p in mine], runs, CENTRAL),
                "z_inside": clustered_rate([p["z_inside"] for p in mine], runs, Z_NOMINAL),
            }
        )
    return rows


def _conditioned(emulator: MultiEmulator, posterior: PosteriorRecord) -> dict[str, float]:
    """The posterior's conditioned inputs, the emulator's other inputs being exactly its sampled
    coordinates (``u_<name>``, in its order); PredictError names both when they are not."""
    held = posterior.document.get("conditioned")
    if not isinstance(held, Mapping) or not all(
        isinstance(v, (int, float)) and not isinstance(v, bool) for v in held.values()
    ):
        raise PredictError(f"{posterior.path}: conditioned {held!r} is not input names with values")
    free = [name for name in emulator.inputs if name not in held]
    sampled = [f"u_{name}" for name in posterior.summary.names]
    if free != sampled:
        raise PredictError(
            f"emulator {emulator.identity}: its free inputs {free} are not the posterior's "
            f"sampled coordinates {sampled} (the posterior conditions {sorted(held)})"
        )
    return {name: float(value) for name, value in held.items()}


def _columns(
    spec: CalibrationSpec, emulator: MultiEmulator, requested: Sequence[str]
) -> tuple[list[tuple[str, str]], list[str], list[dict[str, Any]]]:
    """The supported columns of the requested statistics, the requested statistics (the spec's
    order; every spec statistic when none is named) and the emulator's unsupported columns of
    them. A requested statistic with no supported column is listed, not refused; PredictError
    names ``--statistic`` for an unknown name."""
    names = [statistic.name for statistic in spec.statistics]
    unknown = [name for name in requested if name not in names]
    if unknown:
        raise PredictError(f"--statistic {unknown}: not statistics of the spec {names}")
    chosen = set(requested) or set(names)
    columns = [column for column in emulator.supported if column[0] in chosen]
    unsupported = [
        {"statistic": u.column.statistic, "label": u.column.label, "reason": u.reason}
        for u in emulator.unsupported
        if u.column.statistic in chosen
    ]
    return columns, [n for n in names if n in chosen], unsupported


def _confirmation(
    spec: CalibrationSpec,
    region: Any,
    posterior: PosteriorRecord,
    points: np.ndarray,
    set_name: str,
    identity: str,
    statistics: Sequence[str],
    trained: TrainingData,
    emulator: str,
    workers: int,
    timeout_s: float,
    report: Callable[[str], None],
) -> tuple[list[str], dict[str, Any], int]:
    """Run the proposed set of ``points`` (the searched unit coordinates, at the region's SubSteps)
    through :func:`run_round`, bound to the executable, inputs and run-time inputs read before it.
    ``trained`` is the emulator's training data (``emulator`` its identity): the set is refused,
    before any run, when the inputs read now are not the ones its runs were made under.

    Returns:
        Each row's run key, each key's :class:`~mimic_bench.training.RunColumns` and the number of
        runs the round started.

    Raises:
        PredictError: If the emulator was trained under other inputs than the current ones
            (exit 1).
        StoreError: If an input changed after it was read, a run was interrupted or failed, or a
            run's columns cannot be read (exit 2).
    """
    mapping = resolve_mapping(None)
    check_region_substeps(spec, region.substeps, str(region.path))
    substeps = drawn_substeps(spec, region.substeps, mapping)
    design: SobolDesign = proposed_design(
        spec, set_name, [[*point, *substeps] for point in points], INERT_SEED, mapping
    )
    provenance = {
        "region_sha256": region.sha256,
        "posterior_sha256": posterior.sha256,
        "substeps": region.substeps,
        "inert_seed": INERT_SEED,
    }
    with StoreLock(spec.store):
        inputs = prepare_inputs(spec, spec.store / INPUTS_HASH_CACHE)
    check_trained_inputs(trained, inputs.inputs_sha256, PredictError, emulator)
    result = run_round(
        spec,
        [RoundSet(set_name, design, provenance)],
        workers=workers,
        timeout_s=timeout_s,
        retry_failed=True,
        expected_planned_with={
            "executable_sha256": inputs.executable_sha256,
            "inputs_sha256": inputs.inputs_sha256,
            "reducer_set_identity": identity,
            "binary_sha256": inputs.binary_sha256,
        },
        expected_run_inputs=inputs.run_inputs,
        report=report,
    )
    outcome = result.sets[set_name]
    if outcome.interrupted:
        raise StoreError(f"predict: interrupted at set {set_name} (stored runs are reused)")
    if outcome.status != EXIT_OK:
        failed = [f"{key}: {o.reason}" for key, o in outcome.keys.items() if o.reason]
        raise StoreError(
            f"predict: a run of set {set_name} failed: {'; '.join([*outcome.errors, *failed])}"
        )
    keys = [key for _, key in outcome.rows]
    try:
        with StoreLock(spec.store):
            columns = {
                key: run_columns(spec, spec.store, key, statistics, reducer_identity=identity)
                for key in dict.fromkeys(keys)
            }
    except (StoreLockedError, TrainingError, ExtensionError) as exc:
        raise StoreError(f"predict: a run of set {set_name} cannot be read: {exc}") from exc
    return keys, columns, len(result.started)


def run_values(run: Any) -> dict[tuple[str, str], tuple[float, float]]:
    """A run's finite column values as ``(y, V_run)``, the variance floored as in training."""
    return {
        (name, column.label): (column.y, max(column.variance, VARIANCE_FLOOR))
        for name, columns in run.statistics.items()
        for column in columns
        if math.isfinite(column.y)
    }


def predict_command(
    spec_path: Path,
    repo_root: Path,
    fit_path: Path,
    region_directory: Path,
    *,
    statistics: Sequence[str] = (),
    draws: int = DEFAULT_DRAWS,
    seed: int = 0,
    confirm: int | None = None,
    workers: int = 1,
    timeout_s: float = RUN_TIMEOUT_S,
    report: Callable[[str], None] = print,
) -> int:
    """Run ``predict``. Returns 0 when ``predict-<h>.json`` is written or already holds this output.

    Raises:
        PredictError: For a refused input or option (exit 1), a stale emulator and the other reader
            errors included, and with ``--confirm`` an emulator trained under other inputs than the
            current ones.
        StoreError: With ``--confirm``, for an unusable run argument, a missing executable, an input
            changed after it was read, or a run that failed or was interrupted (exit 2).
    """
    if confirm is not None:
        if confirm > draws:
            raise PredictError(
                f"--confirm {confirm} exceeds --draws {draws}: it runs the first draws"
            )
        check_run_arguments(workers, timeout_s, None)
    spec = load_calibration_spec(Path(spec_path), Path(repo_root))
    fit = load_fit_definition(Path(fit_path), spec)
    store, directory = spec.store, Path(region_directory)
    if directory.resolve().parent != (store / REGIONS).resolve():
        raise PredictError(f"--region {directory}: not a directory of {store / REGIONS}")
    identity = reducer_set_identity(spec)
    with StoreLock(store):
        region = read_region_directory(
            directory, spec, fit, reducer_identity=identity, error=PredictError
        )
        posterior = read_posterior(
            directory, region, spec, fit, reducer_identity=identity, error=PredictError
        )
        emulator = load_emulator(store, region.document["emulator"])
        trained = emulator_training(spec, store, emulator)
    conditioned = _conditioned(emulator, posterior)
    columns, names, unsupported = _columns(spec, emulator, statistics)
    predicted = [n for n in names if any(c[0] == n for c in columns)]
    if confirm is not None and not columns:
        raise PredictError(f"--confirm: no supported column of {names} to test")
    rows = posterior.full.reshape(-1, posterior.full.shape[-1])
    if draws > len(rows):
        raise PredictError(
            f"--draws {draws} exceeds the {len(rows)} rows of {posterior.draws_path}"
        )
    validation = region.document.get("validation", "not recorded")
    report(_validation_text(validation))
    convergence = posterior.document["convergence"]
    short = [entry["name"] for entry in convergence["shortfall"]]
    settled = convergence.get("settled")  # recorded by posterior format 4 only
    record = {
        "converged": convergence["converged"],
        "short": short,
        "draws_short": convergence["draws_short"],
        **({} if settled is None else {"settled": dict(settled)}),
    }
    if not convergence["converged"]:
        report(
            f"posterior not converged: {_shortfalls(record)}; the band is only as good as the chain"
        )
    report(
        f"predict: {draws} draws of {len(rows)} stored rows (seed {seed}), {len(columns)} columns "
        f"of {len(names)} statistics"
        + (f"; --confirm requests {confirm} runs" if confirm is not None else "")
    )
    chosen = np.random.default_rng(seed).choice(len(rows), size=draws, replace=False)
    prediction = emulator.predict(rows[chosen], conditioned, columns)
    thinning = convergence.get("stored_thinning")
    units = {info.name: info.output_space for info in statistic_infos(spec)}
    entries = band_entries(prediction, posterior.levels)
    for entry in entries:
        entry["unit"] = units[entry["statistic"]]
    document: dict[str, Any] = {
        "format_version": FORMAT_VERSION,
        "spec": {"sha256": region.document["spec"]["sha256"]},
        "fit": {"name": fit.name, "identity": fit.identity},
        "emulator": emulator.identity,
        "region": {"directory": directory.name, "sha256": region.sha256},
        "posterior": {"sha256": posterior.sha256, "draws_sha256": posterior.draws_sha256},
        "statistics": names,
        "draws": draws,
        "seed": seed,
        "levels": list(posterior.levels),
        "conditioned": conditioned,
        "stored_thinning": "absent" if thinning is None else thinning,
        "convergence": record,
        "validation": validation,
        "note": PREDICT_NOTE,
        "unsupported": unsupported,
        "columns": entries,
        "confirm": None,
    }
    started = None
    identifying = {
        "statistics": names,
        "draws": draws,
        "seed": seed,
        "confirm": confirm,
        "region_sha256": region.sha256,
        "posterior_sha256": posterior.sha256,
        "emulator": emulator.identity,
    }
    digest = hashlib.sha256(canonical_json(identifying).encode("utf-8")).hexdigest()[:12]
    if confirm is not None:
        set_name = f"{PREDICT_SET_PREFIX}-{digest}"
        keys, run_cols, started = _confirmation(
            spec,
            region,
            posterior,
            rows[chosen[:confirm], : len(region.names)],
            set_name,
            identity,
            predicted,
            trained,
            emulator.identity,
            workers,
            timeout_s,
            report,
        )
        pairs, missing = judge_pairs(
            prediction, keys, {key: run_values(run) for key, run in run_cols.items()}
        )
        document["confirm"] = {
            "set": set_name,
            "rows": confirm,
            "unique_runs": len(run_cols),
            "runs": [{"draw": int(chosen[j]), "run": key} for j, key in enumerate(keys)],
            "pairs": pairs,
            "missing": missing,
            "statistics": statistic_rates(pairs, predicted),
        }
    path = directory / f"{PREDICT_JSON_PREFIX}{digest}.json"
    outputs = {
        path: (json.dumps(document, indent=2, allow_nan=False) + "\n").encode("utf-8"),
        path.with_suffix(".md"): _markdown(document).encode("utf-8"),
    }
    with StoreLock(store):
        earlier = path.exists() and _earlier_writer(path.read_bytes(), document)
        if earlier and differences(path.read_bytes(), document, UNCOMPARED_FIELDS):
            raise _other_content(path)
        for target, data in outputs.items():
            # A prediction an earlier writer wrote without UNCOMPARED_FIELDS keeps its tables.
            if not earlier and target.exists() and target.read_bytes() != data:
                raise _other_content(target)
        new = [target for target in outputs if not target.exists()]
        for target in new:
            write_atomic(target, outputs[target])
    _report_summary(
        report,
        document,
        started,
        f"{'wrote' if new else 'unchanged (already written)'} {' and '.join(map(str, outputs))}",
    )
    return EXIT_OK


def _validation_text(block: Any) -> str:
    """The region's recorded emulator validation as one line (``not recorded`` for a region written
    without one)."""
    if not isinstance(block, Mapping):
        return f"validation: {block}"
    reason = f" ({block['reason']})" if "reason" in block else ""
    found = ", ".join(entry["file"] for entry in block["records"]) or "none"
    return f"validation: {block['status']}{reason}; records: {found}"


def _rate_text(label: str, rate: Mapping[str, Any]) -> str:
    """``label`` with a clustered rate: observed of the pairs, the nominal and the interval, which
    is named unreliable below :data:`MIN_RATE_RUNS` runs."""
    observed = "none" if rate["observed"] is None else f"{rate['observed']:.3f}"
    if rate["runs"] < MIN_RATE_RUNS:
        interval = f"interval unreliable from {rate['runs']} runs, under {MIN_RATE_RUNS}"
    else:
        interval = f"{rate['interval'][0]:.3f}-{rate['interval'][1]:.3f}"
    return f"{label} {observed} of {rate['pairs']} (nominal {rate['nominal']:g}, {interval})"


def _earlier_writer(written: bytes, document: Mapping[str, Any]) -> bool:
    """Whether ``written`` is a prediction an earlier writer wrote: its ``convergence`` block lacks
    a field of :data:`UNCOMPARED_FIELDS` that ``document``'s holds."""
    try:
        found = json.loads(written.decode("utf-8"))["convergence"]
    except (UnicodeDecodeError, ValueError, KeyError, TypeError):
        return False
    held = document["convergence"]
    return isinstance(found, dict) and any(
        key in held and key not in found for _, key in UNCOMPARED_FIELDS
    )


def _other_content(target: Path) -> PredictError:
    return PredictError(
        f"{target}: already holds other content; a written prediction is never replaced, so move "
        "it aside to predict again"
    )


def _shortfalls(convergence: Mapping[str, Any]) -> str:
    """What keeps a posterior from converged, from the record's ``convergence`` block: the short
    coordinates, too few draws, and a chain not settled (when the posterior records it)."""
    reasons = []
    if convergence["short"]:
        reasons.append(f"short coordinates {', '.join(convergence['short'])}")
    if convergence["draws_short"]:
        reasons.append("too few draws")
    settled = convergence.get("settled")
    if settled is not None and not settled["met"]:
        reasons.append(settling_shortfall(settled, "{:.3g}".format))
    return "; ".join(reasons) or "no shortfall recorded"


def _markdown(document: Mapping[str, Any]) -> str:
    """The tables of ``document``, under one line of its qualification (the region's validation
    status and whether the posterior converged): per statistic, each column's unit, median and
    bands at the posterior's levels and, with a confirmation, the two rates. Every number is in
    the JSON."""
    head = ["column", "unit", "median"]
    for level in document["levels"]:
        head += [f"{level * 100:g}% predictive", f"{level * 100:g}% parameter"]
    confirm = document["confirm"]
    rates = {} if confirm is None else {row["statistic"]: row for row in confirm["statistics"]}
    validation = document["validation"]
    status = validation["status"] if isinstance(validation, Mapping) else validation
    convergence = document["convergence"]
    posterior = (
        "converged" if convergence["converged"] else f"not converged, {_shortfalls(convergence)}"
    )
    lines = [
        f"# predict {document['region']['directory']}",
        "",
        f"Validation: {status}. Posterior: {posterior}.",
        "",
    ]
    for name in document["statistics"]:
        lines += [f"## {name}", "", "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
        for column in (c for c in document["columns"] if c["statistic"] == name):
            cells = [column["label"], column["unit"], f"{column['median']:.4g}"]
            for band in column["bands"]:
                cells += [
                    f"{band[kind][0]:.4g} to {band[kind][1]:.4g}"
                    for kind in ("predictive", "parameter")
                ]
            lines.append("| " + " | ".join(cells) + " |")
        lines.append("")
        if name in rates:
            inside = _rate_text(f"Inside the central {CENTRAL:g}:", rates[name]["inside"])
            lines += [f"- {inside}", f"- {_rate_text('|z| < 2:', rates[name]['z_inside'])}", ""]
    return "\n".join(lines)


def _report_summary(report, document: Mapping[str, Any], started: int | None, line: str) -> None:
    """Print the per-statistic summary, with a confirmation its three counts, and ``line``."""
    confirm = document["confirm"]
    rates = {} if confirm is None else {row["statistic"]: row for row in confirm["statistics"]}
    for name in document["statistics"]:
        count = sum(1 for column in document["columns"] if column["statistic"] == name)
        text = f"  {name}: {count} columns predicted"
        if name in rates:
            inside = _rate_text(f"inside the central {CENTRAL:g}", rates[name]["inside"])
            text += f"; {inside}; {_rate_text('|z| < 2', rates[name]['z_inside'])}"
        report(text)
    if confirm is not None:
        report(
            f"confirm: {confirm['rows']} rows requested, {confirm['unique_runs']} unique run keys, "
            f"{started} runs started; {len(confirm['missing'])} pairs with no run value not judged"
        )
    for entry in document["unsupported"]:
        report(f"  unsupported {entry['statistic']}/{entry['label']}: {entry['reason']}")
    report(line)
