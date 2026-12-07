"""``compare``: two calibrations' stored outputs set side by side, the differences reported with
their noise references and never judged. The command's usage, options and exit statuses are in the
*Commands* section of ``bench/mimic-bench/README.md``.

Each side, A and B, is a spec and fit definition (B's default to A's) and the stored outputs of one
calibration: a region directory written by ``region --posterior`` and, for both sides or neither, a
``benchmark.json``, a ``check.json`` and a confirmation. :func:`mimic_bench.report.load_inputs`
reads and checks each side against its own spec and fit, holding that side's store lock; nothing is
written to either store and nothing is recomputed.

Two sides are refused (:class:`CompareError`, naming both files) when their fit definitions,
searched parameters (name, scale, declared range: the two specs', so an empty region's null
``ranges`` does not matter), posterior coordinates or levels, benchmark score rules or pair grids
differ (:func:`check_comparable`). Their spec files, reducer sets, emulators, settings, conditioned
inputs and ``stored_thinning`` are reported, never refused.

Every difference is B minus A and every ratio B over A; a value with no meaning (a ratio of a zero
volume, the Jaccard index of two empty sets, an aggregate over no pair) is null.

* Regions: the volume fraction, count and 95% interval of each (the interval is sampling error on
  one emulator only, :data:`mimic_bench.region.VOLUME_INTERVAL_SCOPE`), their difference, ratio and
  interval overlap (the shared length over the union's); the projected-shape total variation
  ``TV = 0.5 * sum |a/sum(a) - b/sum(b)|`` of the non-implausible counts on each pair of searched
  parameters against the TV of two samples drawn from the pooled cell probabilities
  (:data:`TV_NULL_DRAWS` draws, a generator seeded :data:`TV_NULL_SEED` per pair; a pair with no
  counts on a side is not judged); and, for regions of one sample size, seed and number of searched
  parameters (the same Sobol points), the Jaccard index and the exact conditional 95% interval of
  the volume difference: with ``b`` and ``c`` the points non-implausible only in A and only in B and
  ``m = b + c``, the Clopper-Pearson interval of ``c / m`` mapped by ``(2 p - 1) m / n``.
* Posteriors, per sampled coordinate: the recorded intervals, widths and overlap; the shift of the
  stored draws' median in A's 68% widths; and the Wasserstein-1 distance
  ``mean |q_A(p) - q_B(p)|`` over ``p = (k + 0.5) / QUANTILE_POINTS`` of the pooled unit-coordinate
  draws, beside each side's split-half distance (first against second half of the stored steps),
  the noise reference. The check that the draws reproduce the recorded intervals is informational
  when the chain is thinned.
* Benchmarks, checks and confirmations when both sides give them: best scores, the distance between
  the best points in unit coordinates, each parameter's shift, ratio, position against the other
  side's 90% interval and face of the search box, the agreement blocks, each statistic's check
  chi-squared per point and confirmation difference; and each side's ``validation`` blocks.

``compare.json`` (``format_version`` 1) holds every number as ``{"value": v, "from": [tags]}``, each
tag naming a file of its ``files`` table by path and SHA-256 (``a.region``, ``b.draws``); the
Markdown is written from the JSON's values to six significant digits, so it holds no number the JSON
lacks, and text that is not a cited number is in code spans.

Usage:
    compare_command(spec_path, repo_root, fit_path, a_region=Path("regions/..."),
                    b_region=Path("regions/..."), out=Path("compare"))
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Callable, Collection, Mapping, Sequence

import numpy as np
from mimic_bench.region import CONFIDENCE, VOLUME_INTERVAL_SCOPE
from mimic_bench.report import Inputs, load_inputs
from scipy.stats import binomtest

FORMAT_VERSION = 1
COMPARE_JSON = "compare.json"
COMPARE_MD = "compare.md"

TV_NULL_SEED = 20261203
"""The seed of the generator made afresh for each pair's total-variation null."""

TV_NULL_DRAWS = 1000
"""The draws of each total-variation null."""

QUANTILE_POINTS = 2000
"""The quantile levels ``(k + 0.5) / QUANTILE_POINTS`` the Wasserstein-1 distance averages over."""

NOT_RECORDED = "not recorded"
"""What a field an artifact was written without is shown as."""

NOT_GIVEN = "not given"
"""What an output the command was not given is shown as."""

A, B = "a", "b"
"""The sides' tag prefixes."""


class CompareError(ValueError):
    """A comparison that cannot be made as asked: a refused input (exit 1)."""


# Numbers and their sources.


def _plain(value: Any) -> Any:
    """A number as JSON holds it: an integer as is, a finite float, else null (non-finite)."""
    if isinstance(value, (int, np.integer)) and not isinstance(value, (bool, np.bool_)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        return float(value) if math.isfinite(value) else None
    return value


def num(value: Any, *tags: str) -> dict[str, Any]:
    """``value`` (null when it is not finite or has no meaning) cited to the files ``tags`` name."""
    return {"value": _plain(value), "from": list(tags)}


def traced(value: Any, *tags: str) -> Any:
    """``value`` with every number in it cited to ``tags`` (text, flags and nulls as they are)."""
    if isinstance(value, Mapping):
        return {str(k): traced(v, *tags) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [traced(v, *tags) for v in value]
    if isinstance(value, (int, float, np.integer, np.floating)) and not isinstance(value, bool):
        return num(value, *tags)
    return value


def _tag(side: str, name: str) -> str:
    return f"{side}.{name}"


# Region.


def interval_overlap(a: Sequence[float], b: Sequence[float]) -> float | None:
    """The length two ``(low, high)`` intervals share over the length of their union (0 when they
    are disjoint; None for a union of no length)."""
    union = max(a[1], b[1]) - min(a[0], b[0])
    if union <= 0:
        return None
    return max(min(a[1], b[1]) - max(a[0], b[0]), 0.0) / union


def total_variation(a: np.ndarray, b: np.ndarray) -> float | None:
    """``0.5 * sum |a/sum(a) - b/sum(b)|`` of two tables of counts; None (not judged) when either
    sums to zero."""
    a, b = np.asarray(a, dtype=np.float64).ravel(), np.asarray(b, dtype=np.float64).ravel()
    if a.sum() == 0 or b.sum() == 0:
        return None
    return float(0.5 * np.abs(a / a.sum() - b / b.sum()).sum())


def tv_null(a: np.ndarray, b: np.ndarray) -> tuple[float, float]:
    """The median and 95th percentile of the total variation between two samples of ``sum(a)``
    and ``sum(b)`` counts drawn from the pooled cell probabilities (``a + b`` normalised), with a
    generator seeded :data:`TV_NULL_SEED`. The tables must each sum to a positive count."""
    a, b = np.asarray(a, dtype=np.float64).ravel(), np.asarray(b, dtype=np.float64).ravel()
    pooled = (a + b) / (a + b).sum()
    rng = np.random.default_rng(TV_NULL_SEED)
    x = rng.multinomial(int(a.sum()), pooled, size=TV_NULL_DRAWS) / a.sum()
    y = rng.multinomial(int(b.sum()), pooled, size=TV_NULL_DRAWS) / b.sum()
    draws = 0.5 * np.abs(x - y).sum(axis=1)
    return float(np.median(draws)), float(np.percentile(draws, 95))


def paired_volume(a: np.ndarray, b: np.ndarray) -> dict[str, Any]:
    """What two verdict arrays over the same sample points (True: non-implausible) say together:
    the Jaccard index (None for two empty sets), the volume difference B minus A and its exact
    conditional interval at :data:`~mimic_bench.region.CONFIDENCE` (None, with a reason, when no
    point differs)."""
    a, b = np.asarray(a, dtype=bool), np.asarray(b, dtype=bool)
    only_a, only_b = int(np.count_nonzero(a & ~b)), int(np.count_nonzero(b & ~a))
    union = int(np.count_nonzero(a | b))
    m = only_a + only_b
    interval = None
    if m:
        ci = binomtest(only_b, m).proportion_ci(confidence_level=CONFIDENCE, method="exact")
        interval = [(2 * p - 1) * m / a.size for p in (float(ci.low), float(ci.high))]
    return {
        "jaccard": None if union == 0 else (union - m) / union,
        "only_a": only_a,
        "only_b": only_b,
        "difference": (only_b - only_a) / a.size,
        "interval": interval,
        "reason": None if m else "no sample point differs",
    }


_PAIRED = ("jaccard", "only_a", "only_b", "difference")

BOXES = ("spec_box", "box")
"""The two boxes of a confirmation: the spec's and the one the best point was re-run on."""

BOX_FIELDS = ("first_file", "last_file", "n_files", "total_files", "volume_mpc3_h3")
"""What a confirmation records of a box (the fields it lacks are left out): a confirmation is
differenced with another only when every one of them is equal, since a file range of another
simulation covers another volume."""


def _counts(inputs: Inputs) -> np.ndarray:
    """The region's non-implausible counts per pair cell.

    Raises:
        CompareError: If they are not non-negative integers, one table per pair.
    """
    grids = np.asarray(inputs.region_npz["grid_inside"], dtype=np.float64)
    path = inputs.files["region.npz"][0]
    if (
        grids.ndim != 3
        or grids.shape[0] != len(inputs.region_npz["pairs"])
        or not np.all(np.isfinite(grids))
        or np.any(grids < 0)
        or np.any(grids != np.floor(grids))
    ):
        raise CompareError(f"{path}: grid_inside is not one table of counts per pair")
    return grids


def _volume(inputs: Inputs, side: str) -> dict[str, Any]:
    volume, tag = inputs.region["volume"], _tag(side, "region")
    return {
        "fraction": num(volume["fraction"], tag),
        "count": num(volume["non_implausible"], tag),
        "sample": num(volume["sample"], tag),
        "interval": [num(v, tag) for v in volume["interval"]],
    }


def compare_regions(a: Inputs, b: Inputs) -> dict[str, Any]:
    """The regions' volumes, projected shapes and paired volume (see the module docstring)."""
    region_tags = (_tag(A, "region"), _tag(B, "region"))
    npz_tags = (_tag(A, "region.npz"), _tag(B, "region.npz"))
    va, vb = a.region["volume"], b.region["volume"]
    fa, fb = va.number("fraction"), vb.number("fraction")
    like = a.region["emulator"] == b.region["emulator"]
    ga, gb = _counts(a), _counts(b)
    names = list(a.summary.searched_names)
    pairs = []
    for (i, j), cells_a, cells_b in zip(a.region_npz["pairs"], ga, gb, strict=True):
        tv = total_variation(cells_a, cells_b)
        null = None if tv is None else tv_null(cells_a, cells_b)
        pairs.append(
            {
                "pair": [names[i], names[j]],
                "tv": num(tv, *npz_tags),
                "null_median": num(None if null is None else null[0], *npz_tags),
                "null_p95": num(None if null is None else null[1], *npz_tags),
                "above_null": None if tv is None else tv > null[1],
            }
        )
    judged = [p for p in pairs if p["above_null"] is not None]
    values = [p["tv"]["value"] for p in judged]
    same = {
        "n": a.region["settings"]["n"] == b.region["settings"]["n"],
        "seed": a.region["settings"]["seed"] == b.region["settings"]["seed"],
        "searched parameters": len(names) == len(b.summary.searched_names),
    }
    paired = None
    if all(same.values()):
        paired = paired_volume(a.region_npz["non_implausible"], b.region_npz["non_implausible"])
    return {
        "scope": VOLUME_INTERVAL_SCOPE,
        "like_for_like": "like for like" if like else "not like for like",
        "a": _volume(a, A),
        "b": _volume(b, B),
        "difference": num(fb - fa, *region_tags),
        "ratio": num(None if fa == 0 else fb / fa, *region_tags),
        "interval_overlap": num(
            interval_overlap(va.get("interval"), vb.get("interval")), *region_tags
        ),
        "shape": {
            "pairs": pairs,
            "judged": num(len(judged), *npz_tags),
            "not_judged": num(len(pairs) - len(judged), *npz_tags),
            "tv_median": num(float(np.median(values)) if values else None, *npz_tags),
            "tv_max": num(max(values) if values else None, *npz_tags),
            "above_null": num(sum(p["above_null"] for p in judged) if judged else None, *npz_tags),
        },
        "paired": (
            {
                **{k: num(paired[k], *npz_tags) for k in _PAIRED},
                "interval": (
                    None
                    if paired["interval"] is None
                    else [num(v, *npz_tags) for v in paired["interval"]]
                ),
                "reason": paired["reason"],
            }
            if paired is not None
            else "unpaired: not the same " + ", ".join(k for k, ok in same.items() if not ok)
        ),
    }


# Posterior.


def wasserstein1(x: np.ndarray, y: np.ndarray) -> float:
    """``mean |q_x(p) - q_y(p)|`` over ``p = (k + 0.5) / QUANTILE_POINTS`` of two samples."""
    p = (np.arange(QUANTILE_POINTS) + 0.5) / QUANTILE_POINTS
    return float(np.mean(np.abs(np.quantile(x, p) - np.quantile(y, p))))


def split_half(chain: np.ndarray) -> float:
    """The Wasserstein-1 distance of the first against the second half of a coordinate's steps,
    its chain of shape (steps, walkers)."""
    half = chain.shape[0] // 2
    return wasserstein1(chain[:half].ravel(), chain[half:].ravel())


def thinning(inputs: Inputs) -> int | None:
    """The ``stored_thinning`` the posterior records, None when it records none."""
    return inputs.posterior["convergence"].get("stored_thinning")


def interval_reproduction(inputs: Inputs) -> float:
    """The largest difference between a recorded unit interval and the one the stored draws give."""
    worst = 0.0
    for d, row in enumerate(inputs.summary.parameters):
        values = inputs.chain[:, :, d].ravel()
        for interval in row.intervals:
            tail = (1.0 - interval.level) / 2.0
            low, high = np.quantile(values, [tail, 1.0 - tail])
            worst = max(worst, abs(low - interval.unit[0]), abs(high - interval.unit[1]))
    return float(worst)


def _stored(inputs: Inputs, side: str) -> dict[str, Any]:
    """The side's ``stored_thinning`` and the check that its draws reproduce its recorded
    intervals, which only an unthinned chain can: a thinned side's check is not computed."""
    k = thinning(inputs)
    thinned = k not in (None, 1)
    tags = (_tag(side, "posterior"), _tag(side, "draws"))
    return {
        "stored_thinning": "absent" if k is None else num(k, tags[0]),
        "interval_check": {
            "max_abs_difference": num(None if thinned else interval_reproduction(inputs), *tags),
            "informational": thinned,
            "reason": (
                "not computed: the draws are every k-th step, so they cannot reproduce intervals "
                "recorded over the whole retained chain"
                if thinned
                else None
            ),
        },
    }


def compare_posteriors(a: Inputs, b: Inputs) -> dict[str, Any]:
    """Each sampled coordinate's intervals, median shift and Wasserstein-1 distance, with the
    split-half distances as their noise reference."""
    posteriors = (_tag(A, "posterior"), _tag(B, "posterior"))
    draws = (_tag(A, "draws"), _tag(B, "draws"))
    rows = []
    for d, (row_a, row_b) in enumerate(
        zip(a.summary.parameters, b.summary.parameters, strict=True)
    ):
        col_a, col_b = a.chain[:, :, d], b.chain[:, :, d]
        width = row_a.interval(0.68).width
        shift = float(np.median(col_b) - np.median(col_a))
        rows.append(
            {
                "name": row_a.name,
                "inert": row_a.inert,
                "intervals": [
                    {
                        "level": num(ia.level, posteriors[0]),
                        "a": [num(v, posteriors[0]) for v in ia.unit],
                        "b": [num(v, posteriors[1]) for v in ib.unit],
                        "width_a": num(ia.width, posteriors[0]),
                        "width_b": num(ib.width, posteriors[1]),
                        "overlap": num(interval_overlap(ia.unit, ib.unit), *posteriors),
                    }
                    for ia, ib in zip(row_a.intervals, row_b.intervals, strict=True)
                ],
                "median_a": num(np.median(col_a), draws[0]),
                "median_b": num(np.median(col_b), draws[1]),
                "median_shift_in_a_widths": num(
                    None if width == 0 else shift / width, *posteriors, *draws
                ),
                "wasserstein1": num(wasserstein1(col_a.ravel(), col_b.ravel()), *draws),
                "split_half_wasserstein1_a": num(split_half(col_a), draws[0]),
                "split_half_wasserstein1_b": num(split_half(col_b), draws[1]),
            }
        )
    split = [
        v["value"]
        for r in rows
        for v in (r["split_half_wasserstein1_a"], r["split_half_wasserstein1_b"])
    ]
    return {
        "a": _stored(a, A),
        "b": _stored(b, B),
        "coordinates": rows,
        "largest_wasserstein1": num(max(r["wasserstein1"]["value"] for r in rows), *draws),
        "largest_split_half_wasserstein1": num(max(split), *draws),
    }


# Benchmarks, checks, confirmations and validation.


def _face(best: Mapping[str, Any], name: str) -> str:
    faces = best.get("on_face")
    return NOT_RECORDED if not isinstance(faces, Mapping) else faces.get(name) or "none"


def _inside(unit: float, interval: Sequence[float]) -> bool:
    return bool(interval[0] <= unit <= interval[1])


def compare_benchmarks(a: Inputs, b: Inputs) -> dict[str, Any]:
    """The best scores and points, parameter by parameter, and the agreement blocks."""
    tags = (_tag(A, "benchmark"), _tag(B, "benchmark"))
    posteriors = (_tag(A, "posterior"), _tag(B, "posterior"))
    best_a, best_b = a.benchmark["best"], b.benchmark["best"]
    names = [p.name for p in a.spec.parameters.searched]
    both = set(a.benchmark["constrained"]) & set(b.benchmark["constrained"])
    unit_a = np.array([best_a["unit"].number(n) for n in names])
    unit_b = np.array([best_b["unit"].number(n) for n in names])
    keep = np.array([n in both for n in names])
    score_a, score_b = best_a.number("score"), best_b.number("score")
    scored = math.isfinite(score_a) and math.isfinite(score_b)

    def if_scored(value):
        return value if scored else None

    parameters = []
    for i, name in enumerate(names):
        row_a, row_b = a.summary.parameters[i], b.summary.parameters[i]
        shift = if_scored(float(unit_b[i] - unit_a[i]))
        width_a, width_b = row_a.interval(0.68).width, row_b.interval(0.68).width
        phys_a, phys_b = best_a["physical"].number(name), best_b["physical"].number(name)
        parameters.append(
            {
                "name": name,
                "unit_shift": num(shift, *tags),
                "shift_in_a_widths": num(
                    None if width_a == 0 or not scored else shift / width_a, *tags, *posteriors
                ),
                "shift_in_b_widths": num(
                    None if width_b == 0 or not scored else shift / width_b, *tags, *posteriors
                ),
                "physical_ratio": num(
                    None if phys_a == 0 or not scored else phys_b / phys_a, *tags
                ),
                "a_inside_b_90": if_scored(_inside(unit_a[i], row_b.interval(0.90).unit)),
                "b_inside_a_90": if_scored(_inside(unit_b[i], row_a.interval(0.90).unit)),
                "face_a": _face(best_a, name),
                "face_b": _face(best_b, name),
            }
        )
    return {
        "best_key_a": best_a["key"],
        "best_key_b": best_b["key"],
        "score_a": num(score_a, tags[0]),
        "score_b": num(score_b, tags[1]),
        "score_difference": num(score_b - score_a, *tags),
        "not_compared": (
            None
            if scored
            else "a side's best run has no score (every evaluation failed), so its point is not "
            "compared"
        ),
        "distance_all": num(if_scored(float(np.linalg.norm(unit_b - unit_a))), *tags),
        "distance_constrained_in_both": num(
            float(np.linalg.norm((unit_b - unit_a)[keep])) if scored else None,
            *tags,
        ),
        "constrained_in_both": num(int(keep.sum()), *tags),
        "parameters": parameters,
        "agreement_a": traced(a.benchmark["agreement"], tags[0]),
        "agreement_b": traced(b.benchmark["agreement"], tags[1]),
    }


def _by_statistic(records: Sequence[Mapping[str, Any]], key: str) -> dict[str, Any]:
    return {record[key]: record for record in records}


def _paired_statistics(
    a: Sequence[Any],
    b: Sequence[Any],
    key: str,
    fields: Mapping[str, str],
    tags: tuple[str, str],
    differenced: Collection[str],
) -> list[dict[str, Any]]:
    """One row per statistic either side has: its ``fields`` for A, for B and, for the labels in
    ``differenced``, their difference (null for the others)."""
    rows_a, rows_b = _by_statistic(a, key), _by_statistic(b, key)
    rows = []
    for name in [*rows_a, *(n for n in rows_b if n not in rows_a)]:
        row: dict[str, Any] = {"statistic": name}
        for field, label in fields.items():
            va = rows_a[name].get(field) if name in rows_a else None
            vb = rows_b[name].get(field) if name in rows_b else None
            row[label + "_a"], row[label + "_b"] = num(va, tags[0]), num(vb, tags[1])
            numbers = label in differenced and all(isinstance(v, (int, float)) for v in (va, vb))
            row[label + "_difference"] = num(vb - va if numbers else None, *tags)
        rows.append(row)
    return rows


def compare_checks(a: Inputs, b: Inputs) -> dict[str, Any]:
    """Each held-back statistic's recorded chi-squared per point and points beyond the sigma
    limit, with the two check definitions' identities and the limits each check used. Statistics
    of definitions of other identities are not comparable, so their values are kept and no
    difference is given; points beyond the limit are not differenced when the limits differ."""
    tags = (_tag(A, "check"), _tag(B, "check"))
    identities = [i.check["check_definition"]["identity"] for i in (a, b)]
    limits = [
        {k: i.check["check"][k] for k in ("chi2_per_point_limit", "sigma_limit")} for i in (a, b)
    ]
    same = identities[0] == identities[1]
    same_limit = limits[0]["sigma_limit"] == limits[1]["sigma_limit"]
    return {
        "definitions": {"a": identities[0], "b": identities[1], "same": same},
        "limits": {
            "a": traced(limits[0], tags[0]),
            "b": traced(limits[1], tags[1]),
            "same_sigma_limit": same_limit,
        },
        "statistics": _paired_statistics(
            a.check["check"]["statistics"],
            b.check["check"]["statistics"],
            "statistic",
            {"chi2_per_point": "chi2_per_point", "points_beyond_sigma_limit": "beyond"},
            tags,
            ({"chi2_per_point"} | ({"beyond"} if same_limit else set())) if same else (),
        ),
    }


def compare_confirmations(a: Inputs, b: Inputs) -> dict[str, Any]:
    """Each statistic's largest ``|difference|`` in sigma, with its column, and the rule version
    (absent: 1) and tree-file boxes each confirmation records. Confirmations of other rules or
    boxes are not comparable, so their values are kept and no difference is given."""
    tags = (_tag(A, "confirm"), _tag(B, "confirm"))
    rules = [i.confirm.get("rule_version", 1) for i in (a, b)]
    boxes = [
        {k: {f: i.confirm[k][f] for f in BOX_FIELDS if f in i.confirm[k]} for k in BOXES}
        for i in (a, b)
    ]
    same = rules[0] == rules[1] and boxes[0] == boxes[1]
    rows = _paired_statistics(
        a.confirm["statistics"],
        b.confirm["statistics"],
        "statistic",
        {"largest_abs_difference_sigma": "largest_sigma"},
        tags,
        {"largest_sigma"} if same else (),
    )
    for row in rows:
        for side, inputs in ((A, a), (B, b)):
            found = _by_statistic(inputs.confirm["statistics"], "statistic").get(row["statistic"])
            row["column_" + side] = None if found is None else found.get("largest_column")
    return {
        "rules": {
            "a": num(rules[0], tags[0]),
            "b": num(rules[1], tags[1]),
            "same": rules[0] == rules[1],
        },
        "boxes": {
            "a": traced(boxes[0], tags[0]),
            "b": traced(boxes[1], tags[1]),
            "same": boxes[0] == boxes[1],
        },
        "statistics": rows,
    }


def _validation(document: Mapping[str, Any] | None) -> Any:
    block = None if document is None else document.get("validation")
    if not isinstance(block, Mapping):
        return NOT_RECORDED
    return {"status": block["status"], "records": [r["file"] for r in block["records"]]}


# The comparison.


def check_comparable(a: Inputs, b: Inputs) -> None:
    """Refuse two sides that cannot be compared (see the module docstring).

    Raises:
        CompareError: Naming both files and what differs.
    """

    def refuse(files: tuple[Any, Any], what: str, found: tuple[Any, Any]) -> None:
        raise CompareError(
            f"{files[0]} and {files[1]}: {what} differ ({found[0]!r} against {found[1]!r}); "
            "the two cannot be compared"
        )

    def searched(inputs: Inputs) -> list[tuple[str, str, tuple[float, ...]]]:
        return [(p.name, p.scale, tuple(p.range)) for p in inputs.spec.parameters.searched]

    pairs = (
        (
            (a.fit.source, b.fit.source),
            "fit definition identities",
            (a.fit.identity, b.fit.identity),
        ),
        (
            (a.spec.source, b.spec.source),
            "searched parameters (name, scale, range)",
            (searched(a), searched(b)),
        ),
        (
            (a.files["posterior"][0], b.files["posterior"][0]),
            "sampled coordinates and inert coordinate",
            tuple((list(p["sampled"]), p["inert"]["name"]) for p in (a.posterior, b.posterior)),
        ),
        (
            (a.files["posterior"][0], b.files["posterior"][0]),
            "posterior levels",
            (a.summary.levels, b.summary.levels),
        ),
    )
    for files, what, found in pairs:
        if found[0] != found[1]:
            refuse(files, what, found)
    npz = (a.files["region.npz"][0], b.files["region.npz"][0])
    if not np.array_equal(a.region_npz["pairs"], b.region_npz["pairs"]) or (
        _counts(a).shape != _counts(b).shape
    ):
        refuse(
            npz,
            "pair grids",
            (a.region_npz["grid_inside"].shape, b.region_npz["grid_inside"].shape),
        )
    if a.benchmark is not None and a.benchmark["score_rule"] != b.benchmark["score_rule"]:
        refuse(
            (a.files["benchmark"][0], b.files["benchmark"][0]),
            "score rules",
            (a.benchmark["score_rule"], b.benchmark["score_rule"]),
        )


def compare_document(a: Inputs, b: Inputs) -> dict[str, Any]:
    """``compare.json``'s content for two loaded sides (see the module docstring).

    Raises:
        CompareError: If they cannot be compared.
    """
    check_comparable(a, b)
    files = {
        _tag(side, tag): {"file": str(path), "sha256": digest}
        for side, inputs in ((A, a), (B, b))
        for tag, (path, digest) in inputs.files.items()
    }
    document: dict[str, Any] = {
        "format_version": FORMAT_VERSION,
        "note": "every difference is B minus A and every ratio B over A; nothing here is a verdict",
        "files": files,
        "inputs": {
            side: {
                "spec_sha256": inputs.spec_sha256,
                "reducer_set_identity": inputs.reducer_identity,
                "emulator": inputs.region["emulator"],
                "settings": traced(inputs.region["settings"], _tag(side, "region")),
                "conditioned": traced(inputs.region["conditioned"], _tag(side, "region")),
                "benchmark_settings": (
                    NOT_GIVEN
                    if inputs.benchmark is None
                    else traced(inputs.benchmark["settings"], _tag(side, "benchmark"))
                ),
            }
            for side, inputs in ((A, a), (B, b))
        },
        "regions": compare_regions(a, b),
        "posteriors": compare_posteriors(a, b),
        "validation": {
            side: {
                "region": _validation(inputs.region),
                "benchmark": (
                    NOT_GIVEN if inputs.benchmark is None else _validation(inputs.benchmark)
                ),
            }
            for side, inputs in ((A, a), (B, b))
        },
    }
    if a.benchmark is not None:
        document["benchmarks"] = compare_benchmarks(a, b)
    if a.check is not None:
        document["checks"] = compare_checks(a, b)
    if a.confirm is not None:
        document["confirmations"] = compare_confirmations(a, b)
    return document


# The Markdown.


def _cell(value: Any) -> str:
    """A leaf as written (six significant digits; null as ``n/a``), text in a code span."""
    if isinstance(value, dict):
        value = value["value"]
    if value is None:
        return "n/a"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return f"{value:.6g}"
    return f"`{value}`"


def _pick(item: Any, path: str) -> Any:
    for part in path.split("."):
        item = item[int(part)] if isinstance(item, list) else item[part]
    return item


def _table(items: Sequence[Any], columns: str) -> list[str]:
    """A table with a row per item and a column per ``header=path`` of ``columns`` (``;``
    separated; a bare name is both), the path a dotted key into the item."""
    pairs = []
    for column in columns.split(";"):
        header, _, path = column.partition("=")
        pairs.append((header, path or header))
    return [
        "| " + " | ".join(header.strip() for header, _ in pairs) + " |",
        "|" + "---|" * len(pairs),
        *(
            "| " + " | ".join(_cell(_pick(item, path.strip())) for _, path in pairs) + " |"
            for item in items
        ),
        "",
    ]


def _validation_text(block: Any) -> str:
    if not isinstance(block, Mapping):
        return block
    return f"{block['status']}: {', '.join(block['records']) or 'no records'}"


def _agreement_lines(side: str, block: Mapping[str, Any]) -> list[str]:
    """One side's recorded agreement block: a line of its scores and the thresholds they were
    judged by, its null control when it records one, and a table of its constrained parameters."""

    def got(key: str, source: Mapping[str, Any] = block) -> Any:
        return source.get(key, NOT_RECORDED)

    def scores(source: Mapping[str, Any]) -> str:
        values = got("best_scores", source)
        return ", ".join(_cell(v) for v in values) if isinstance(values, list) else _cell(values)

    line = (
        f"Side {side.upper()} agreement: best scores {scores(block)}; spread "
        f"{_cell(got('spread'))} against {_cell(got('allowed'))} (margin "
        f"{_cell(got('score_margin'))} + fraction {_cell(got('score_fraction'))} x the lowest "
        f"{_cell(got('lowest'))}); scores agree {_cell(got('scores_agree'))}; agree "
        f"{_cell(got('agree'))}; vacuous {_cell(got('vacuous'))}."
    )
    null = block.get("null")
    if isinstance(null, Mapping):
        line += (
            f" Null control: best scores {scores(null)}; spread {_cell(got('spread', null))} "
            f"against {_cell(got('allowed', null))}; scores agree "
            f"{_cell(got('scores_agree', null))}."
        )
    parameters = block.get("parameters", [])
    return [
        line,
        "",
        *(
            _table(parameters, "parameter=name; spread; width=interval_68_width; agree")
            if parameters
            else []
        ),
    ]


def compare_markdown(document: Mapping[str, Any]) -> str:
    """``compare.md``: a headline table, then one table per section, from ``document`` alone."""
    regions, posteriors = document["regions"], document["posteriors"]
    shape, benchmarks = regions["shape"], document.get("benchmarks")
    sides = {s: {"side": s.upper()} for s in (A, B)}
    levels = posteriors["coordinates"][0]["intervals"]
    fraction = {s: regions[s]["fraction"] for s in sides}
    headline = [
        dict(
            q="volume fraction", **fraction, d=regions["difference"], n=regions["interval_overlap"]
        ),
        dict(q="projected-shape TV, median", d=shape["tv_median"], n=shape["above_null"]),
        dict(
            q="posterior Wasserstein-1, largest",
            d=posteriors["largest_wasserstein1"],
            n=posteriors["largest_split_half_wasserstein1"],
        ),
    ]
    if benchmarks:
        headline.append(
            dict(
                q="best score",
                a=benchmarks["score_a"],
                b=benchmarks["score_b"],
                d=benchmarks["score_difference"],
            )
        )
    lines = [
        "# Comparison of two calibrations",
        "",
        f"{document['note']}. Volume intervals: {regions['scope']}; {regions['like_for_like']}.",
        "",
        "## Headline (noise reference: the volume intervals' overlap, the TV pairs above the null, "
        "the largest split-half Wasserstein-1)",
        "",
        *_table(
            [{"a": None, "b": None, "d": None, "n": None, **row} for row in headline],
            "quantity=q; A=a; B=b; difference=d; noise reference=n",
        ),
        "## Regions",
        "",
        *_table(
            [{**sides[s], **regions[s]} for s in sides],
            "side=side; volume fraction=fraction; count=count; sample=sample; "
            "interval low=interval.0; interval high=interval.1",
        ),
        *_table(
            [{**regions, **shape}],
            "ratio=ratio; pairs judged=judged; not judged=not_judged; TV median=tv_median; "
            "TV max=tv_max; above the null=above_null",
        ),
    ]
    paired = regions["paired"]
    if isinstance(paired, str):
        lines += [f"Volumes: {paired}.", ""]
    else:
        low, high = paired["interval"] or (None, None)
        lines += [
            f"Volumes paired: Jaccard index {_cell(paired['jaccard'])}, difference "
            f"{_cell(paired['difference'])}, conditional `95%` interval {_cell(low)} to "
            f"{_cell(high)}" + (f" ({paired['reason']})." if paired["reason"] else "."),
            "",
        ]
    overlaps = "; ".join(
        f"overlap at {_cell(v['level'])}=intervals.{i}.overlap" for i, v in enumerate(levels)
    )
    lines += [
        "## Posteriors",
        "",
        *_table(
            [{**sides[s], **posteriors[s], **posteriors[s]["interval_check"]} for s in sides],
            "side=side; stored thinning=stored_thinning; "
            "interval check difference=max_abs_difference; informational=informational; "
            "reason=reason",
        ),
        *_table(
            posteriors["coordinates"],
            f"coordinate=name; inert=inert; {overlaps}; "
            "median shift (A's `68%` widths)=median_shift_in_a_widths; Wasserstein-1=wasserstein1; "
            "split-half Wasserstein-1, A=split_half_wasserstein1_a; "
            "split-half Wasserstein-1, B=split_half_wasserstein1_b",
        ),
    ]
    if benchmarks:
        lines += [
            "## Benchmarks",
            "",
            f"Best-point distance {_cell(benchmarks['distance_all'])} over every searched "
            f"parameter and {_cell(benchmarks['distance_constrained_in_both'])} over the "
            f"{_cell(benchmarks['constrained_in_both'])} constrained in both."
            + (
                f" Not compared: {benchmarks['not_compared']}."
                if benchmarks["not_compared"]
                else ""
            ),
            "",
            *_table(
                benchmarks["parameters"],
                "parameter=name; unit shift=unit_shift; in A's widths=shift_in_a_widths; "
                "in B's widths=shift_in_b_widths; physical ratio=physical_ratio; "
                "A inside B's `90%`=a_inside_b_90; B inside A's `90%`=b_inside_a_90; "
                "face A=face_a; face B=face_b",
            ),
            *(line for s in sides for line in _agreement_lines(s, benchmarks["agreement_" + s])),
        ]
    if "checks" in document:
        definitions, limits = document["checks"]["definitions"], document["checks"]["limits"]
        lines += [
            "## Held-back checks",
            "",
            (
                "The two check definitions are the same."
                if definitions["same"]
                else f"The two check definitions differ ({_cell(definitions['a'])} and "
                f"{_cell(definitions['b'])}), so no statistic is differenced."
            ),
            "",
            "Limits (chi-squared per point, sigma): "
            f"A {_cell(limits['a']['chi2_per_point_limit'])}, "
            f"{_cell(limits['a']['sigma_limit'])}; B {_cell(limits['b']['chi2_per_point_limit'])}, "
            f"{_cell(limits['b']['sigma_limit'])}"
            + (
                "."
                if limits["same_sigma_limit"]
                else "; points beyond the limit are not differenced."
            ),
            "",
            *_table(
                document["checks"]["statistics"],
                "statistic=statistic; chi2_per_point_a; chi2_per_point_b; "
                "chi2_per_point_difference; beyond_a; beyond_b; beyond_difference",
            ),
        ]
    if "confirmations" in document:
        confirmations = document["confirmations"]
        rules, boxes = confirmations["rules"], confirmations["boxes"]
        same = rules["same"] and boxes["same"]

        def files(side: str) -> str:
            return ", ".join(
                f"{k} {_cell(v.get('first_file'))} to {_cell(v.get('last_file'))} (volume "
                f"{_cell(v.get('volume_mpc3_h3'))}, {_cell(v.get('n_files'))} of "
                f"{_cell(v.get('total_files'))} files)"
                for k, v in boxes[side].items()
            )

        lines += [
            "## Confirmations",
            "",
            f"Rule A {_cell(rules['a'])}, B {_cell(rules['b'])}; tree files A {files('a')}, "
            f"B {files('b')}" + ("." if same else "; the largest differences are not differenced."),
            "",
            *_table(
                confirmations["statistics"],
                "statistic=statistic; largest_sigma_a; largest_sigma_b; "
                "largest_sigma_difference; column_a; column_b",
            ),
        ]
    text = [
        {
            "side": s.upper(),
            **{k: _validation_text(v) for k, v in document["validation"][s].items()},
        }
        for s in sides
    ]
    lines += ["## Validation", "", *_table(text, "side=side; region=region; benchmark=benchmark")]
    return "\n".join(lines).rstrip("\n") + "\n"


def _json_bytes(document: Mapping[str, Any]) -> bytes:
    return (json.dumps(document, indent=2, allow_nan=False) + "\n").encode("utf-8")


def compare_command(
    spec_path: Path,
    repo_root: Path,
    fit_path: Path,
    *,
    a_region: Path,
    b_region: Path,
    out: Path,
    b_spec: Path | None = None,
    b_fit: Path | None = None,
    a_benchmark: Path | None = None,
    b_benchmark: Path | None = None,
    a_check: Path | None = None,
    b_check: Path | None = None,
    a_confirm: Path | None = None,
    b_confirm: Path | None = None,
    report: Callable[[str], None] = print,
) -> int:
    """Run ``compare``: read and check each side, compare them and write ``compare.json`` and
    ``compare.md`` to ``out`` (see the module docstring). Returns 0.

    Raises:
        CompareError: For every refusal of the module docstring (exit 1).
        ReportError, CalibrationSpecError, FitDefinitionError, ExtensionError, MetadataError,
        StoreLockedError: As :func:`mimic_bench.report.load_inputs` (exit 1).
    """
    out = Path(out)
    for name, one, other in (
        ("benchmark", a_benchmark, b_benchmark),
        ("check", a_check, b_check),
        ("confirm", a_confirm, b_confirm),
    ):
        if (one is None) != (other is None):
            raise CompareError(f"--a-{name} and --b-{name} are given together or not at all")
    if a_benchmark is None and (a_check or a_confirm):
        raise CompareError(
            "--a-check, --a-confirm and their --b- options link their run to a benchmark: "
            "give --a-benchmark and --b-benchmark with them"
        )
    sides = []
    for spec, fit, region, benchmark, check, confirm in (
        (spec_path, fit_path, a_region, a_benchmark, a_check, a_confirm),
        (b_spec or spec_path, b_fit or fit_path, b_region, b_benchmark, b_check, b_confirm),
    ):
        inputs = load_inputs(
            spec,
            repo_root,
            fit,
            region=region,
            benchmark=benchmark,
            check=check,
            confirm=confirm,
            out=out,
        )
        sides.append(inputs)
    document = compare_document(*sides)
    payloads = {
        COMPARE_JSON: _json_bytes(document),
        COMPARE_MD: compare_markdown(document).encode("utf-8"),
    }
    try:
        out.mkdir(parents=True, exist_ok=False)
    except FileExistsError as exc:
        raise CompareError(f"{out}: exists; a comparison is never written over another") from exc
    for name, data in payloads.items():
        (out / name).write_bytes(data)
    report(f"wrote {out / COMPARE_MD} and {out / COMPARE_JSON}")
    return 0
