"""``trend``: calibrations of one model along the ``SubSteps`` axis set side by side, each entry's
posterior against a declared reference entry's, judging nothing. Usage and exit statuses:
``README.md``, *Commands*.

Each entry is a spec and a region directory with its posterior, read and checked with the one fit
definition by :func:`mimic_bench.report_inputs.load_inputs`, whose refusals stand; nothing is
written to any store and nothing is recomputed. The entries are refused (:class:`TrendError`)
unless, as far as the current files show, they differ only in ``SubSteps``
(:func:`check_entries`): one model, simulation and box, one fit identity and reducer-set identity,
the same searched parameters (name, scale, range and order), the same posterior levels, and
run-file templates of the same bytes now. A region records no template digest, so a template
edited between two regions is not seen. Each entry's ``SubSteps`` is its region's
``settings.substeps``, a positive integer, no two entries alike, and the reference is one of them.

``numerics`` is the numerics settings the shared template states, under which ``SubSteps`` is
read: the reference's spec's ``held_fixed`` entries of reason
:data:`~mimic_bench.calibration_spec.HELD_NUMERICS`, in that order. Each entry's ``executable``
is the origin SHA-256 of its store's lineage (:func:`~mimic_bench.store_inputs.read_lineage`),
null for a store with none; ``same_executable`` is true when every entry names one origin, false
when they name several, and null when any names none. It is provenance and refuses nothing: two
builds of one source differ in their bytes.

Every shift is the entry's minus the reference's. The measures are ``compare``'s
(:func:`~mimic_bench.compare.wasserstein1`, :func:`~mimic_bench.compare.split_half`,
:func:`~mimic_bench.compare.convergence_summary`): intervals from each full-chain summary (in
physical units), medians and distances from the stored draws. The median shift is in unit
coordinates over the reference's 68% width, and null for every entry when that width is 0. The
split-half distances are the noise reference of the sampler within each chain; they exclude the
emulator's error.

``trend.json`` (``format_version`` 1) holds plain values and lists each entry's input files with
their SHA-256; ``trend.md`` is written from its values to six significant digits, so it holds no
number the JSON lacks.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np
from mimic_bench.calibration_spec import HELD_NUMERICS
from mimic_bench.compare import (
    cell,
    convergence_summary,
    json_bytes,
    plain,
    split_half,
    table,
    wasserstein1,
)
from mimic_bench.design import _from_unit
from mimic_bench.report_inputs import Inputs, load_inputs
from mimic_bench.store_inputs import read_lineage

FORMAT_VERSION = 1
TREND_JSON = "trend.json"
TREND_MD = "trend.md"

NOTE = (
    "every shift is the entry minus the reference; the split-half distances measure the "
    "sampler's noise within each chain only and exclude the emulator's error; shared_emulator is "
    "provenance, not a statement about how the entries' emulator errors are related; "
    "same_executable is provenance, not a check; nothing here is a verdict"
)
"""The note ``trend.json`` and ``trend.md`` carry."""

ALIKE: tuple[tuple[str, Callable[[Inputs], Any]], ...] = (
    ("model", lambda i: i.spec.model),
    ("simulation", lambda i: i.spec.simulation),
    ("box", lambda i: dataclasses.asdict(i.spec.box)),
    ("fit identity", lambda i: i.fit.identity),
    ("reducer-set identity", lambda i: i.reducer_identity),
    (
        "searched parameters",
        lambda i: [(p.name, p.scale, tuple(p.range)) for p in i.spec.parameters.searched],
    ),
    ("posterior levels", lambda i: i.summary.levels),
    ("template SHA-256", lambda i: i.files["template"][1]),
)
"""What every entry must share, each with how it is read from an entry; the template's digest is
that of its file as it is now (:func:`~mimic_bench.report_inputs.load_inputs` registers it)."""


class TrendError(ValueError):
    """A trend that cannot be made as asked: a refused input (exit 1)."""


def _named(inputs: Inputs) -> str:
    """An entry as a refusal names it: its spec file and region directory."""
    return f"{inputs.spec.source} with {inputs.files['region'][0].parent}"


def _substeps(inputs: Inputs) -> int:
    value = inputs.region["settings"]["substeps"]
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise TrendError(
            f"settings.substeps: {inputs.files['region'][0]} records {value!r}, not a positive "
            "integer"
        )
    return value


def check_entries(entries: Sequence[Inputs], reference: int) -> list[tuple[int, Inputs]]:
    """The entries as ``(SubSteps, inputs)`` in increasing ``SubSteps``, refused unless they differ
    only in ``SubSteps`` as the current files show (see the module docstring) and ``reference`` is
    one entry's.

    Raises:
        TrendError: Its message starting with the field at fault (``model``, ``settings.substeps``,
            ``--reference``, ...) and naming the entries.
    """
    if len(entries) < 2:
        raise TrendError(f"entries: {len(entries)} given; a trend needs at least two")
    steps = [_substeps(inputs) for inputs in entries]
    first = entries[0]
    for field, read in ALIKE:
        for inputs in entries[1:]:
            if read(inputs) != read(first):
                raise TrendError(
                    f"{field}: {_named(first)} has {read(first)!r}, {_named(inputs)} has "
                    f"{read(inputs)!r}; the entries of a trend differ only in SubSteps"
                )
    by_steps: dict[int, Inputs] = {}
    for value, inputs in zip(steps, entries, strict=True):
        if value in by_steps:
            raise TrendError(
                f"settings.substeps: {_named(by_steps[value])} and {_named(inputs)} both record "
                f"SubSteps {value}"
            )
        by_steps[value] = inputs
    if reference not in by_steps:
        raise TrendError(
            f"--reference: {reference} is not one of the entries' SubSteps {sorted(by_steps)}"
        )
    return sorted(by_steps.items(), key=lambda item: item[0])


def _executable(inputs: Inputs) -> str | None:
    """The origin SHA-256 of the entry's store's lineage, or None when the store has none."""
    lineage = read_lineage(inputs.spec.store)
    return None if lineage is None else lineage.origin


def _entry(steps: int, inputs: Inputs) -> dict[str, Any]:
    volume = inputs.region["volume"]
    return {
        "substeps": steps,
        "spec": {"file": str(inputs.spec.source), "sha256": inputs.spec_sha256},
        "region": str(inputs.files["region"][0].parent),
        "emulator": inputs.region["emulator"],
        "executable": _executable(inputs),
        "volume": {"fraction": volume.number("fraction"), "interval": list(volume["interval"])},
        "empty_region": inputs.posterior.flag("region_empty"),
        "usable_columns": [
            [column["statistic"], column["label"]]
            for column in inputs.region["masked_columns"]["columns"]
        ],
        "validation_status": inputs.region["validation"]["status"],
        "convergence": convergence_summary(inputs),
    }


def _parameter(d: int, ordered: Sequence[tuple[int, Inputs]], reference: Inputs) -> dict:
    """The ``d``-th searched parameter's row: per entry its intervals, median and non-implausible
    range, and its shift and distances from the reference."""
    parameter = reference.spec.parameters.searched[d]
    ref_column = reference.chain[:, :, d]
    ref_median = float(np.median(ref_column))
    ref_width = reference.summary.parameters[d].interval(0.68).width
    rows = []
    for steps, inputs in ordered:
        column = inputs.chain[:, :, d]
        median = float(np.median(column))
        bounding = inputs.region["bounding_box"]
        rows.append(
            {
                "substeps": steps,
                "intervals": [
                    {"level": i.level, "physical": list(i.physical)}
                    for i in inputs.summary.parameters[d].intervals
                ],
                "median": _from_unit(median, parameter.range, parameter.scale),
                "non_implausible": (
                    None if bounding is None else bounding[parameter.name]["physical"]
                ),
                "median_shift_in_reference_widths": (
                    None if ref_width == 0 else (median - ref_median) / ref_width
                ),
                "wasserstein1": wasserstein1(column.ravel(), ref_column.ravel()),
                "split_half_wasserstein1": split_half(column),
                "split_half_wasserstein1_reference": split_half(ref_column),
            }
        )
    return {
        "name": parameter.name,
        "scale": parameter.scale,
        "range": list(parameter.range),
        "entries": rows,
    }


def trend_document(entries: Sequence[Inputs], reference: int) -> dict[str, Any]:
    """``trend.json``'s content for the loaded entries and the reference ``SubSteps``.

    Raises:
        TrendError: As :func:`check_entries`.
    """
    ordered = check_entries(entries, reference)
    by_steps = dict(ordered)
    rows = [_entry(steps, inputs) for steps, inputs in ordered]
    first = rows[0]
    executables = {row["executable"] for row in rows}
    count = len(by_steps[reference].spec.parameters.searched)
    return plain(
        {
            "format_version": FORMAT_VERSION,
            "note": NOTE,
            "reference": reference,
            "shared_emulator": all(row["emulator"] == first["emulator"] for row in rows),
            "same_columns": all(row["usable_columns"] == first["usable_columns"] for row in rows),
            "same_executable": None if None in executables else len(executables) == 1,
            "numerics": [
                {"key": held.key, "value": held.value}
                for held in by_steps[reference].spec.held_fixed
                if held.reason == HELD_NUMERICS
            ],
            "files": {
                f"ss{steps}.{tag}": {"file": str(path), "sha256": digest}
                for steps, inputs in ordered
                for tag, (path, digest) in inputs.files.items()
            },
            "entries": rows,
            "parameters": [_parameter(d, ordered, by_steps[reference]) for d in range(count)],
        }
    )


def _at_level(intervals: Sequence[Mapping[str, Any]], level: float) -> Any:
    """The physical bounds of the interval at ``level``, whatever the intervals' order, or None
    when there is none. :func:`check_entries` compares the posteriors' ``summary.levels``; that
    each row's intervals hold exactly those levels is the posterior writer's invariant, not a
    check, so a level a row lacks is shown as ``n/a`` rather than refused."""
    found = [interval["physical"] for interval in intervals if interval["level"] == level]
    return found[0] if found else None


def trend_markdown(document: Mapping[str, Any]) -> str:
    """``trend.md``: the three flags, the template's numerics settings and the note, the entries,
    then a table per parameter, from ``document`` alone."""
    numerics = "; ".join(f"{cell(n['key'])} {cell(n['value'])}" for n in document["numerics"])
    lines = [
        "# Calibrations along the SubSteps axis",
        "",
        f"- Shared emulator: {cell(document['shared_emulator'])}",
        f"- Same usable columns: {cell(document['same_columns'])}",
        f"- Same executable: {cell(document['same_executable'])}",
        f"- Numerics settings the template states: {numerics or 'none'}",
        f"- Note: {document['note']}.",
        f"- Reference: SubSteps {cell(document['reference'])}.",
        "",
        "## Entries",
        "",
    ]
    entries = [
        {
            **entry,
            "columns": ", ".join(f"{s} {label}" for s, label in entry["usable_columns"]),
            "executable": None if entry["executable"] is None else entry["executable"][:12],
        }
        for entry in document["entries"]
    ]
    lines += table(
        entries,
        "SubSteps=substeps; emulator; executable; volume fraction=volume.fraction; "
        "volume interval=volume.interval; empty region=empty_region; "
        "validation=validation_status; converged=convergence.converged; "
        "lowest ESS=convergence.lowest_ess; stored thinning=convergence.stored_thinning; "
        "usable columns=columns; spec=spec.file; region",
    )
    for parameter in document["parameters"]:
        levels = sorted(
            {interval["level"] for row in parameter["entries"] for interval in row["intervals"]}
        )
        rows = [
            {**row, "by_level": [_at_level(row["intervals"], level) for level in levels]}
            for row in parameter["entries"]
        ]
        intervals = "; ".join(
            f"{cell(level)} interval=by_level.{k}" for k, level in enumerate(levels)
        )
        lines += [
            f"## {cell(parameter['name'])} ({parameter['scale']}, {cell(parameter['range'])})",
            "",
            *table(
                rows,
                f"SubSteps=substeps; {intervals}; median; non-implausible=non_implausible; "
                "median shift (reference widths)=median_shift_in_reference_widths; "
                "Wasserstein-1=wasserstein1; split-half Wasserstein-1=split_half_wasserstein1; "
                "reference's split-half Wasserstein-1=split_half_wasserstein1_reference",
            ),
        ]
    return "\n".join(lines).rstrip("\n") + "\n"


def trend_command(
    spec_path: Path,
    repo_root: Path,
    fit_path: Path,
    *,
    regions: Sequence[Path],
    entries: Sequence[tuple[Path, Path]],
    reference: int,
    out: Path,
    report: Callable[[str], None] = print,
) -> int:
    """Run ``trend``: write ``trend.json`` and ``trend.md`` to a new ``out``. Returns 0.

    Each of ``regions`` (at least one, as the command line requires) is a region directory of
    ``spec_path`` and each of ``entries`` a spec and a region directory of it; every one is read
    with ``fit_path``, and ``out`` is checked against every entry's store.

    Raises:
        TrendError: For fewer than two entries, entries that differ in more than ``SubSteps``, or a
            refused ``reference`` or ``out`` (exit 1).
        ReportError, CalibrationSpecError, FitDefinitionError, ExtensionError, MetadataError: As
            :func:`mimic_bench.report_inputs.load_inputs` (exit 1).
    """
    out = Path(out)
    pairs = [*((spec_path, region) for region in regions), *entries]
    loaded = [
        load_inputs(spec, repo_root, fit_path, region=region, out=out, out_what="trend")
        for spec, region in pairs
    ]
    document = trend_document(loaded, reference)
    payloads = {
        TREND_JSON: json_bytes(document),
        TREND_MD: trend_markdown(document).encode("utf-8"),
    }
    try:
        out.mkdir(parents=True, exist_ok=False)
    except FileExistsError as exc:
        raise TrendError(f"{out}: exists; a trend is never written over another") from exc
    for name, data in payloads.items():
        (out / name).write_bytes(data)
    report(f"wrote {out / TREND_MD} and {out / TREND_JSON}")
    return 0
