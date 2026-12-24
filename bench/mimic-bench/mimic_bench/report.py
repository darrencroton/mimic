"""The report: ``report.md``, its figures and ``report.json``, from a calibration's stored outputs.

It reads the calibration spec, a fit definition and any stored outputs the earlier commands wrote (a
sensitivity analysis, a region directory with its posterior, a benchmark, a check, a confirmation).
It fits no emulator, runs no Mimic and recomputes no region, posterior, score or check: every number
it writes is a value one of those files holds, or one computed from a stored file by a stated rule
(each parameter's two flags by :func:`mimic_bench.posterior.classify` on the summary
``posterior.json`` records, and the posterior CDF at the shipped value from the stored draws, which
may be thinned). Its inputs are read and checked by :func:`mimic_bench.report_inputs.load_inputs`,
whose refusals (:class:`ReportError`) come before anything is written. Use is described in
``README.md``, *Commands* (``report``).

The parameter table gives every searched parameter two flags: *constrained* (its 90% width as a
fraction of its searched range, in its scale coordinate, at most ``--width-threshold``) and
*degenerate* (``|r|`` above the ``r_threshold``, 0.5, with another searched parameter); a parameter
may be both. The inert coordinate the posterior samples is the last row, marked, with the region's
conditioned value in its region cell. The benchmark's agreement verdict rests on its own
classification, made with the thresholds ``benchmark.json`` records: the report prints them, cited
``[benchmark]``, beside the verdict, names the parameters the benchmark judged constrained, and
says so when those thresholds differ from the report's own, which the parameter table uses (it
prints rather than refuses, because the report takes no ``--r-threshold``).

Tracing. Every number in ``report.md`` is written as ``<value> [<tag>]``, the tag naming the one
file it comes from; the *Sources* table at the top resolves each tag to that file's path, relative
to the spec's store (the spec, the run-file template, ``parameter_ranges.yaml`` and the fit
definition are repository files, reached by ``../`` paths), and its SHA-256. Tags are unique, each
names one file, and the table lists only the files some number cites (:class:`Sources`). The
thresholds the command was given are written to ``report.json`` beside ``report.md``, which the tag
``[settings]`` names. Text that is not a number (names, labels such as ``[9.5, 9.6)``, keys and
hashes) is written in code spans, so the numbers outside them are exactly the cited values. A
figure is not a number: its caption says what it is drawn from, without a tag.

Everything is computed and every figure rendered in memory first; then the output directory is
created and ``figures/*.png``, ``report.json`` and ``report.md`` are written. The store lock is not
taken: every input is a file written once, published whole by a rename and cross-checked against
the SHA-256 the files resting on it record, so a report can be made while another command runs and
on a read-only store. Figures are drawn on matplotlib's Agg canvas, imported when a figure is drawn.
"""

from __future__ import annotations

import io
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np
from mimic_bench.calibration_spec import CalibrationSpec
from mimic_bench.component_contracts import target_columns
from mimic_bench.fit_definition import FitDefinition
from mimic_bench.metadata import read_parameter_modules
from mimic_bench.posterior import (
    ESS_SHORT,
    LENGTH_SHORT,
    RHAT_SHORT,
    RHAT_UNAVAILABLE,
    WINDOW_SHORT,
    ParameterClass,
    Summary,
    classify,
    settling_shortfall,
)
from mimic_bench.region import VOLUME_INTERVAL_SCOPE, rule_of_three_value
from mimic_bench.report_inputs import (
    DEFAULT_WIDTH_THRESHOLD,
    LEVELS,
    Inputs,
    Record,
    RecordList,
    ReportError,
    Sources,
    is_numeric,
    load_inputs,
)

FORMAT_VERSION = 1

REPORT_MD = "report.md"
REPORT_JSON = "report.json"
FIGURES = "figures"

NOT_FINITE = "not finite"
"""How a value a file records as JSON null (a non-finite number) is written."""


def _records(value: Any, where: str) -> RecordList:
    """``value`` as a list of records.

    Raises:
        ReportError: If it is not a list.
    """
    if not isinstance(value, list):
        raise ReportError(f"{where}: {value!r} is not a list")
    return value


def _format(value: Any) -> str:
    """A number as the report writes it: an integer as is, a float to 6 significant digits, a
    non-finite one (or JSON null) as :data:`NOT_FINITE`.

    Raises:
        TypeError: If ``value`` is neither a number nor None.
    """
    if value is None:
        return NOT_FINITE
    if not is_numeric(value):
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
        convergence = posterior["convergence"]
        short = ", ".join(_code(entry["name"]) for entry in convergence["shortfall"])
        reasons = [f"short: {short}"] if short else []
        reasons += _chain_shortfalls(w, convergence)
        w.add(
            f"Posterior converged: {w.flag(convergence, 'converged')}"
            + (
                f" ({'; '.join(reasons)}; these intervals and flags are not final)"
                if reasons
                else ""
            )
            + ".",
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
        value = w.n(held.value, "template") if is_numeric(held.value) else _code(held.value)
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

NEGLIGIBLE = 0.01
"""A parameter's effect on a statistic is negligible when its range is under this fraction of the
largest range any parameter has on that statistic."""


def _sensitivity_matrix(
    w: Writer,
    document: Record,
    fit: FitDefinition,
    parameters: Sequence[str],
    modules: Mapping[str, Sequence[str]],
) -> None:
    """The sensitivity matrix: a row per searched parameter, a column per statistic.

    The parameters run by their first module, then in ``parameters`` order, those no module
    declares last; the second column names each one's modules. A cell is the parameter's largest
    effect on the statistic: of the statistic's columns that have the parameter's input
    ``u_<name>``, the one with the largest main-effect range, written with that range, its
    direction, the column's label and, in the same parentheses, the range as a multiple of the
    column's sigma_obs (for a column the fit masks) and the input's total index there. A cell is a
    dash when the range is under :data:`NEGLIGIBLE` of the largest any parameter has on the
    statistic, or no column has the input. A parameter with nothing but dashes is left out of the
    table and named in one line below it.
    """
    order = sorted(
        range(len(parameters)),
        key=lambda i: (parameters[i] not in modules, modules.get(parameters[i], ("",))[0], i),
    )
    names = [parameters[i] for i in order]
    statistics = list(document["statistics"])
    best: list[dict[str, tuple[float, Record, Record]]] = []
    sigmas: list[dict[str, float]] = []
    for statistic in statistics:
        found: dict[str, tuple[float, Record, Record]] = {}
        for name in names:
            candidates = [
                (entry.number("range"), column, entry)
                for column in statistic["columns"]
                for entry in column["inputs"]
                if entry["input"] == f"u_{name}" and math.isfinite(entry.number("range"))
            ]
            if candidates:
                found[name] = max(candidates, key=lambda item: item[0])
        leader = max((item[0] for item in found.values()), default=0.0)
        best.append(
            {n: item for n, item in found.items() if item[0] > 0 and item[0] >= NEGLIGIBLE * leader}
        )
        try:
            sigmas.append({o.column.label: o.sigma for o in fit.observed(statistic["name"])})
        except KeyError:  # a statistic outside the fit
            sigmas.append({})
    shown = [n for n in names if any(n in effects for effects in best)]
    rows = []
    for name in shown:
        row = [
            _code(name),
            ", ".join(_code(m) for m in modules[name]) if name in modules else UNGROUPED,
        ]
        for effects, sigma_of in zip(best, sigmas, strict=True):
            if name not in effects:
                row.append("-")
                continue
            range_, column, entry = effects[name]
            sigma = sigma_of.get(column["label"], 0.0)
            detail = [f"{w.n(range_ / sigma, 'sensitivity')} sigma_obs"] if sigma > 0 else []
            detail.append(f"T {w.n(entry['total'], 'sensitivity')}")
            row.append(
                f"{w.n(range_, 'sensitivity')} {entry['direction']} at {_code(column['label'])} "
                f"({'; '.join(detail)})"
            )
        rows.append(row)
    w.add(
        "Each cell is the parameter's largest effect on the statistic: the range of its main "
        "effect over the searched interval, in the unit in the heading, the direction of the "
        "change and the statistic's column it is largest at; in parentheses, that range as a "
        "multiple of the column's sigma_obs (for a column the fit masks) and T, the parameter's "
        "total index at that column. A dash marks a range under a hundredth of the largest any "
        "parameter has on the statistic. The parameters are grouped by the modules that declare "
        f"them, each under every module that does, and {UNGROUPED} when none does.",
        "",
    )
    w.table(
        [
            "parameter",
            "module",
            *(f"{_code(s['name'])} ({_code(s['range_units'])})" for s in statistics),
        ],
        rows,
    )
    quiet = [n for n in names if n not in shown]
    if quiet:
        w.add(
            "No effect above a hundredth of the largest on any statistic: "
            + ", ".join(_code(n) for n in quiet)
            + ".",
            "",
        )


def _sensitivity_section(w: Writer, inputs: Inputs) -> None:
    document = inputs.sensitivity
    settings = document["settings"]
    full = Path(w.sources.relative("sensitivity")).with_suffix(".md")
    w.add(
        "## Sensitivity",
        "",
        f"Emulator {_code(document['emulator'])}, SubSteps "
        f"{w.n(settings['substeps'], 'sensitivity')}, main design n "
        f"{w.n(settings['n'], 'sensitivity')}, "
        f"{w.n(settings['draws'], 'sensitivity')} emulator draws (of the latent function). "
        "Inert inputs: "
        + (", ".join(_code(name) for name in document["inert_inputs"]) or "none")
        + ". Every column's first-order and total indices, role and spread over the draws are in "
        f"{_code(full)}, beside the analysis.",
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
    if change.get("stop_met") is None:
        met = "undetermined (the volume intervals do not settle it)"
    else:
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
            f"{w.n(best['second_largest'], 'region')}, rule-of-three value for the volume fraction "
            f"{w.n(rule_of_three_value(region), 'region')}.",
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
        + "".join(f"; {text}" for text in _chain_shortfalls(w, convergence))
        + f"; the prior's support is {_code(inputs.posterior['prior_support'])}. The region "
        "above is judged with the inert coordinate at its recorded value; the posterior samples "
        "it, so its draws can reach beyond the region's ranges.",
        "",
    )


def _chain_shortfalls(w: Writer, convergence: Record) -> list[str]:
    """What keeps a posterior from converged beside its coordinates' shortfalls: too few retained
    draws, and a retained chain not settled (from the ``convergence.settled`` block, every number
    traced; a posterior of format 2 or 3 records none)."""
    texts = ["too few draws"] if convergence.flag("draws_short") else []
    settled = convergence.get("settled")
    if settled is not None and not settled.flag("met"):
        texts.append(settling_shortfall(settled, lambda value: w.n(value, "posterior")))
    return texts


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
    # A benchmark written under the absolute score rule records its margin and fraction instead.
    relative = "score_null_fraction" in agreement
    rule = (
        f"{w.n(agreement['score_null_fraction'], 'benchmark')} x the start-batch bests' spread"
        if relative
        else f"margin {w.n(agreement['score_margin'], 'benchmark')} + fraction "
        f"{w.n(agreement['score_fraction'], 'benchmark')} x the lowest"
    )
    w.add(
        "Agreement: best scores "
        + ", ".join(w.n(v, "benchmark") for v in agreement["best_scores"])
        + f"; spread {w.n(agreement['spread'], 'benchmark')} against "
        f"{w.n(agreement['allowed'], 'benchmark')} ({rule}): the scores agree "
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
        what, judged = "each search's start-batch best", ""
        if not relative:
            what = f"the same rule on {what}"
            judged = (
                f" against {w.n(null['allowed'], 'benchmark')}: the null's scores agree "
                f"{w.flag(null, 'scores_agree')}"
            )
        w.add(
            f"Null control ({what}): best scores "
            + ", ".join(w.n(v, "benchmark") for v in best_scores)
            + f"; spread {w.n(null['spread'], 'benchmark')}{judged}. Verdict: the searches "
            f"{_code(verdict['searches'])}"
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
    return math.sqrt(variance) if is_numeric(variance) and variance >= 0 else 0.0


def _error(value: Any) -> float:
    """An error bar's half-length: a finite non-negative number, else no bar (0)."""
    ok = is_numeric(value) and math.isfinite(value) and value >= 0
    return float(value) if ok else 0.0


def _y(value: Any) -> float:
    return float(value) if is_numeric(value) else math.nan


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
        CalibrationSpecError, FitDefinitionError, ExtensionError, MetadataError: As
            :func:`load_inputs` (exit 1).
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
