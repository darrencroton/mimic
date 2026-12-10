"""``compare``: two calibrations' stored outputs set side by side, the differences reported with
their noise references and never judged. Usage and exit statuses: ``README.md``, *Commands*.

Each side is a spec, a fit definition and a store (B's default to A's) and the stored outputs of one
calibration, read and checked by :func:`mimic_bench.report_inputs.load_inputs`; nothing is written
to either store and nothing is recomputed.

The parameters are paired once (:func:`pair_parameters`), and every section uses that pairing. A
correspondence file (:func:`load_correspondence`) pairs each of its entries' ``a``, searched on side
A, with its ``b``, searched on side B. When both specs name the same model, a parameter searched on
both sides and named by no entry pairs with itself; across two models a name is not trusted, so
only declared pairs are made. A pair is *compared* only when its two parameters share scale and
declared range, since intervals and draws are compared in unit coordinates; every searched parameter
in no compared pair is listed as not compared, with its reason. Each compared pair is looked up on
each side by that side's own name. What needs the same coordinates on both sides, the projected
shapes, the paired volume and the best-point distances, is withheld unless every searched parameter
of each side is in a compared pair and each pair joins A's i-th searched parameter with B's i-th;
the score difference, and the check and confirmation differences, are withheld unless the two fit
definitions are of one identity, since scores under two fits are not on one scale. A withheld
section is a string giving the reason in its place; a withheld number is null, its reason under its
section's ``withheld``. Two sides are refused (:class:`CompareError`) only for a correspondence file
that is not as described, when their posterior levels differ, or, when they have the same
coordinates, when their pair grids differ (:func:`check_comparable`).

Every difference is B minus A and every ratio B over A; a value with no meaning (a ratio of a zero
volume, the Jaccard index of two empty sets, an aggregate over no pair) is null. The measures whose
definition the code does not show:

* Interval overlap: the length two intervals share over the length of their union.
* Projected-shape total variation ``TV = 0.5 * sum |a/sum(a) - b/sum(b)|`` of the non-implausible
  counts on a pair of searched parameters, against the TV of two samples drawn from the pooled cell
  probabilities (:data:`TV_NULL_DRAWS` draws, a generator seeded :data:`TV_NULL_SEED` per pair).
  That null under-covers the support of a sparse table and is then anti-conservative, so a pair is
  judged only when each side's count averages at least :data:`MIN_CELL_MEAN` a cell over the cells
  either side occupies (:func:`dense_enough`); "above the null" is a count of the judged pairs.
* Paired volume, only for regions of one sample size and seed with the same coordinates on both
  sides (the pairing's ``same``, so the same Sobol points): with ``b`` and ``c`` the points
  non-implausible only in A and only in B and ``m = b + c``, the Clopper-Pearson interval of
  ``c / m`` mapped by ``(2 p - 1) m / n`` is a nominal 95% binomial interval of the volume
  difference that covers the sampling only.
* Wasserstein-1 distance ``mean |q_A(p) - q_B(p)|`` over ``p = (k + 0.5) / QUANTILE_POINTS`` of the
  pooled unit-coordinate draws, beside each side's split-half distance (first against second half
  of the stored steps), its noise reference. That reference understates the noise of a chain that
  has not converged, so each side's ``converged`` and lowest effective sample size are given.

``compare.json`` (``format_version`` 3) holds plain values; each section names under ``from`` the
files its numbers were read from, with their SHA-256, and ``files`` lists every file read. The
Markdown is written from the JSON's values to six significant digits, so it holds no number the JSON
lacks.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import re
from pathlib import Path
from typing import Any, Callable, Collection, Iterator, Mapping, NamedTuple, Sequence

import numpy as np
import yaml
from mimic_bench.calibration_spec import STORE_ENV
from mimic_bench.provenance import sha256_bytes
from mimic_bench.region import CONFIDENCE, VOLUME_INTERVAL_SCOPE
from mimic_bench.report_inputs import Inputs, load_inputs
from mimic_bench.yaml_loading import CoreSchemaLoader
from scipy.stats import binomtest

FORMAT_VERSION = 3
COMPARE_JSON = "compare.json"
COMPARE_MD = "compare.md"

TV_NULL_SEED = 20261203
"""The seed of the generator made afresh for each pair's total-variation null."""

TV_NULL_DRAWS = 1000
"""The draws of each total-variation null."""

MIN_CELL_MEAN = 5
"""The count a cell each side of a pair must average, over the cells either side occupies, for the
pair to be judged against the total-variation null."""

QUANTILE_POINTS = 2000
"""The quantile levels ``(k + 0.5) / QUANTILE_POINTS`` the Wasserstein-1 distance averages over."""

NOT_RECORDED = "not recorded"
"""What a field an artifact was written without is shown as."""

NOT_GIVEN = "not given"
"""What an output the command was not given is shown as."""

NOT_SAME_PARAMETERS = "the two sides do not search the same parameters (name, scale, range, order)"
"""Why what needs the same coordinates on both sides is withheld when their searched parameters
differ."""

NOT_ALIGNED = (
    "the two sides search the same parameters, but they are not paired each with its counterpart "
    "in order (different models, or a correspondence that renames or reorders them)"
)
"""Why what needs the same coordinates on both sides is withheld when their searched parameters
are the same but the pairing does not align them."""

ENTRY_KEYS = ("a", "b", "reason")
"""The keys of each entry of a correspondence file's ``pairs``."""

OTHER_MODELS = "different models: no declared correspondence"
"""Why a parameter both sides search is not compared when their specs name different models and no
correspondence entry names it."""

OTHER_SIDE = "named by the correspondence on the other side"
"""Why a parameter is not compared when the correspondence names it on the other side only."""

OTHER_SCALE = "scale or range differ"
"""Why a pair is not compared when its two parameters differ in scale or declared range."""

NOT_SAME_FIT = "the fit definitions differ, so scores under them are not on one scale"
"""Why the score, check and confirmation differences are withheld."""

A, B = "a", "b"
"""The sides' tag prefixes."""


class CompareError(ValueError):
    """A comparison that cannot be made as asked: a refused input (exit 1)."""


def plain(value: Any) -> Any:
    """``value`` as JSON holds it: numpy numbers as Python ones, a non-finite float as null,
    mappings and sequences item by item."""
    if isinstance(value, Mapping):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        return float(value) if math.isfinite(value) else None
    return value


def _rows(inputs: Inputs) -> dict[str, tuple[int, Any]]:
    """Each sampled coordinate's chain column and posterior summary row, by name."""
    return {row.name: (d, row) for d, row in enumerate(inputs.summary.parameters)}


# Parameters.


def load_correspondence(path: Path) -> dict[str, Any]:
    """A correspondence file: a mapping with the one key ``pairs``, a non-empty list of mappings,
    each with exactly the keys ``a``, ``b`` and ``reason``, all non-empty strings. Returns its
    ``file``, ``sha256`` and ``pairs`` (each entry as a dict). Whether its names are searched is
    checked against the two sides by :func:`pair_parameters`.

    Raises:
        CompareError: For an unreadable file, one that is not YAML (with the loader's message, which
            names the key and line of a repeated or non-scalar key), or one not of that form, naming
            the dotted key at fault (``pairs[2].b``).
    """
    try:
        data = Path(path).read_bytes()
    except OSError as exc:
        raise CompareError(f"{path}: unreadable ({exc.strerror})") from exc
    try:
        raw = yaml.load(data.decode("utf-8"), Loader=CoreSchemaLoader)  # a SafeLoader subclass
    except Exception as exc:
        # Broad on purpose: the file's whole content is input, and PyYAML's constructors raise
        # many types for a tag they cannot build (ValueError for ``!!int abc``, KeyError for
        # ``!!bool maybe``, AttributeError for ``!!timestamp yesterday``, TypeError for an
        # unhashable key); any of them means the file is not YAML the bench accepts.
        raise CompareError(f"{path}: not readable as YAML ({exc})") from exc

    def refuse(key: str, what: str) -> None:
        raise CompareError(f"{path}: {key}: {what}")

    def keys(node: dict, prefix: str, expected: Sequence[str]) -> None:
        for name in node:
            if name not in expected:
                refuse(f"{prefix}{name}", "unknown key")
        for name in expected:
            if name not in node:
                refuse(f"{prefix}{name}", "missing")

    if not isinstance(raw, dict):
        refuse("pairs", "missing (the file must be a mapping with the one key pairs)")
    keys(raw, "", ("pairs",))
    if not isinstance(raw["pairs"], list) or not raw["pairs"]:
        refuse("pairs", "must be a non-empty list of mappings")
    for i, entry in enumerate(raw["pairs"]):
        if not isinstance(entry, dict):
            refuse(f"pairs[{i}]", "must be a mapping with the keys a, b and reason")
        keys(entry, f"pairs[{i}].", ENTRY_KEYS)
        for name in ENTRY_KEYS:
            if not isinstance(entry[name], str) or not entry[name].strip():
                refuse(f"pairs[{i}].{name}", "must be a non-empty string")
    return {"file": str(path), "sha256": sha256_bytes(data), "pairs": raw["pairs"]}


class Pair(NamedTuple):
    """A compared pair: A's name, B's name and the declared reason (None for a pair by name)."""

    a: str
    b: str
    reason: str | None


class Unpaired(NamedTuple):
    """A searched parameter in no compared pair: A's name and B's name (None on a side that has no
    counterpart), why it is not compared, and the declared reason of its pair (None when none was
    declared)."""

    a: str | None
    b: str | None
    why: str
    reason: str | None


def _check_declared(
    correspondence: Mapping[str, Any], searched: Mapping[str, Collection[str]]
) -> None:
    """The refusals of :func:`pair_parameters`, side A's entries checked before side B's;
    ``searched`` holds each side's searched names."""
    for side in (A, B):
        seen = set()
        for i, entry in enumerate(correspondence["pairs"]):
            name = entry[side]
            if name not in searched[side]:
                raise CompareError(
                    f"{correspondence['file']}: pairs[{i}].{side}: {name!r} is not searched on "
                    f"side {side.upper()}"
                )
            if name in seen:
                raise CompareError(
                    f"{correspondence['file']}: {name!r} appears twice among the `{side}` entries"
                )
            seen.add(name)


def pair_parameters(
    a: Inputs, b: Inputs, correspondence: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """The pairing of the two sides' searched parameters (see the module docstring): whether the
    sides have the same coordinates (``same``) and, when they do not, why (``unaligned``:
    :data:`NOT_SAME_PARAMETERS` when their searched parameters differ, else :data:`NOT_ALIGNED`),
    the compared pairs (:class:`Pair`) in A's order, and the parameters in no compared pair
    (:class:`Unpaired`).

    Raises:
        CompareError: For a correspondence entry whose ``a`` is not searched on A or whose ``b`` is
            not searched on B, or a name repeated among the ``a``s or among the ``b``s.
    """
    searched = {
        side: {p.name: (p.scale, tuple(p.range)) for p in inputs.spec.parameters.searched}
        for side, inputs in ((A, a), (B, b))
    }
    declared = []
    if correspondence is not None:
        _check_declared(correspondence, searched)
        declared = correspondence["pairs"]
    named = {side: {entry[side] for entry in declared} for side in (A, B)}
    candidates = {entry[A]: Pair(entry[A], entry[B], entry["reason"]) for entry in declared}
    if a.spec.model == b.spec.model:
        for name in searched[A]:
            if name in searched[B] and name not in named[A] | named[B]:
                candidates[name] = Pair(name, name, None)
    pairs, unpaired = [], []
    for name in searched[A]:
        if name in candidates:
            pair = candidates[name]
            if searched[A][pair.a] == searched[B][pair.b]:
                pairs.append(pair)
            else:
                unpaired.append(Unpaired(pair.a, pair.b, OTHER_SCALE, pair.reason))
        elif name in named[B]:
            unpaired.append(Unpaired(name, None, OTHER_SIDE, None))
        elif name in searched[B]:  # two models: no pair by name
            unpaired.append(Unpaired(name, name, OTHER_MODELS, None))
        else:
            unpaired.append(Unpaired(name, None, "searched in A only", None))
    paired_b = {pair.b for pair in candidates.values()}
    for name in searched[B]:
        if name in paired_b or (name in searched[A] and name not in named[A]):
            continue
        why = OTHER_SIDE if name in named[A] else "searched in B only"
        unpaired.append(Unpaired(None, name, why, None))
    same = len(searched[A]) == len(searched[B])  # zip(strict=True) raises on unequal lengths
    same = same and [(p.a, p.b) for p in pairs] == list(zip(searched[A], searched[B], strict=True))
    alike = list(searched[A].items()) == list(searched[B].items())
    unaligned = None if same else NOT_ALIGNED if alike else NOT_SAME_PARAMETERS
    return {"same": same, "unaligned": unaligned, "pairs": pairs, "unpaired": unpaired}


def compare_parameters(
    a: Inputs, b: Inputs, pairing: Mapping[str, Any], correspondence: Mapping[str, Any] | None
) -> dict[str, Any]:
    """The pairing as ``compare.json`` holds it: whether the sides have the same coordinates, the
    compared parameters (A's names), the compared pairs, the correspondence file, and the
    parameters not compared, each row with its sides' summaries."""

    def summary(inputs: Inputs, name: str | None) -> dict[str, Any] | None:
        if name is None:
            return None
        row = _rows(inputs)[name][1]
        intervals = [{"level": i.level, "physical": list(i.physical)} for i in row.intervals]
        return {"scale": row.scale, "range": list(row.bounds), "intervals": intervals}

    not_compared = [
        {
            "name": row.a if row.a is not None else row.b,
            "name_b": row.b,
            "why": row.why,
            "reason": row.reason,
            "a": summary(a, row.a),
            "b": summary(b, row.b),
        }
        for row in pairing["unpaired"]
    ]
    return {
        "same": pairing["same"],
        "compared": [pair.a for pair in pairing["pairs"]],
        "pairs": [pair._asdict() for pair in pairing["pairs"]],
        "correspondence": (
            None if correspondence is None else {k: correspondence[k] for k in ("file", "sha256")}
        ),
        "not_compared": not_compared,
    }


# Region.


def interval_overlap(a: Sequence[float], b: Sequence[float]) -> float | None:
    """The length two ``(low, high)`` intervals share over the length of their union (0 when they
    are disjoint; None for a union of no length)."""
    union = max(a[1], b[1]) - min(a[0], b[0])
    if union <= 0:
        return None
    return max(min(a[1], b[1]) - max(a[0], b[0]), 0.0) / union


def total_variation(a: np.ndarray, b: np.ndarray) -> float | None:
    """``0.5 * sum |a/sum(a) - b/sum(b)|`` of two tables of counts; None when either sums to
    zero."""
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


def dense_enough(a: np.ndarray, b: np.ndarray) -> bool:
    """Whether two tables of counts are judged against :func:`tv_null`: each sums to at least
    :data:`MIN_CELL_MEAN` times the number of cells either occupies (False when neither does)."""
    a, b = np.asarray(a, dtype=np.float64).ravel(), np.asarray(b, dtype=np.float64).ravel()
    occupied = np.count_nonzero(a + b)
    return bool(occupied and min(a.sum(), b.sum()) >= MIN_CELL_MEAN * occupied)


def paired_volume(a: np.ndarray, b: np.ndarray) -> dict[str, Any]:
    """What two verdict arrays over the same sample points (True: non-implausible) say together:
    the Jaccard index (None for two empty sets), the volume difference B minus A and its nominal
    :data:`~mimic_bench.region.CONFIDENCE` binomial interval, which covers the sampling only (None,
    with a reason, when no point differs)."""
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


VOLUME_FIELDS = (
    ("fraction", "fraction"),
    ("count", "non_implausible"),
    ("sample", "sample"),
    ("interval", "interval"),
)
"""Each side's volume field in ``compare.json`` and the region's field it is read from."""

BOXES = ("spec_box", "box")
"""The two boxes of a confirmation: the spec's and the one the best point was re-run on."""

BOX_FIELDS = ("first_file", "last_file", "n_files", "total_files", "volume_mpc3_h3")
"""What a confirmation records of a box (the fields it lacks are left out): a confirmation is
differenced with another only when every one of them is equal, since a file range of another
simulation covers another volume."""


def _shape(a: Inputs, b: Inputs) -> dict[str, Any]:
    """Each pair's total variation, its null and whether it is judged, and their aggregates."""
    names, grids = a.summary.searched_names, (i.region_npz["grid_inside"] for i in (a, b))
    pairs = []
    for (i, j), cells_a, cells_b in zip(a.region_npz["pairs"], *grids, strict=True):
        tv = total_variation(cells_a, cells_b)
        null = (None, None) if tv is None else tv_null(cells_a, cells_b)
        judged = tv is not None and dense_enough(cells_a, cells_b)
        pairs.append(
            {
                "pair": [names[i], names[j]],
                "tv": tv,
                "null_median": null[0],
                "null_p95": null[1],
                "judged": judged,
                "above_null": tv > null[1] if judged else None,
            }
        )
    judged = [p for p in pairs if p["judged"]]
    values = [p["tv"] for p in judged]
    return {
        "min_cell_mean": MIN_CELL_MEAN,
        "pairs": pairs,
        "judged": len(judged),
        "not_judged": len(pairs) - len(judged),
        "tv_median": float(np.median(values)) if values else None,
        "tv_max": max(values) if values else None,
        "above_null": sum(p["above_null"] for p in judged) if judged else None,
    }


def compare_regions(a: Inputs, b: Inputs, unaligned: str | None) -> dict[str, Any]:
    """The regions' volumes, projected shapes and paired volume (see the module docstring); the
    shapes and the paired volume need the same coordinates on both sides (``unaligned`` None, else
    the pairing's reason why they are not)."""
    va, vb = a.region["volume"], b.region["volume"]
    fa, fb = va.number("fraction"), vb.number("fraction")
    settings_a, settings_b = a.region["settings"], b.region["settings"]
    differ = [key for key in ("n", "seed") if settings_a[key] != settings_b[key]]
    if unaligned == NOT_SAME_PARAMETERS:
        differ.append("searched parameters")
    elif unaligned is not None:
        differ.append("coordinates (alike searched parameters, not paired in order)")
    return {
        "scope": VOLUME_INTERVAL_SCOPE,
        "like_for_like": (
            "like for like" if a.region["emulator"] == b.region["emulator"] else "not like for like"
        ),
        **{side: {k: volume[f] for k, f in VOLUME_FIELDS} for side, volume in ((A, va), (B, vb))},
        "difference": fb - fa,
        "ratio": None if fa == 0 else fb / fa,
        "interval_overlap": interval_overlap(va.get("interval"), vb.get("interval")),
        "shape": _shape(a, b) if unaligned is None else "withheld: " + unaligned,
        "paired": (
            paired_volume(a.region_npz["non_implausible"], b.region_npz["non_implausible"])
            if not differ
            else "unpaired: not the same " + ", ".join(differ)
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


def convergence_summary(inputs: Inputs) -> dict[str, Any]:
    """The posterior's ``stored_thinning`` (``absent`` when it records none), whether it converged
    and the lowest effective sample size of its sampled coordinates."""
    record = inputs.posterior["convergence"]
    k = record.get("stored_thinning")
    return {
        "stored_thinning": "absent" if k is None else k,
        "converged": record["converged"],
        "lowest_ess": min(entry["ess"] for entry in record["parameters"]),
    }


def compare_posteriors(
    a: Inputs, b: Inputs, coordinates: Sequence[tuple[str, str]]
) -> dict[str, Any]:
    """Each of ``coordinates``' intervals, median shift and Wasserstein-1 distance, with the
    split-half distances as their noise reference, and each side's convergence. A coordinate is
    ``(A's name, B's name)``, each looked up on its own side."""
    rows_a, rows_b = _rows(a), _rows(b)
    rows = []
    for name, name_b in coordinates:
        (da, row_a), (db, row_b) = rows_a[name], rows_b[name_b]
        col_a, col_b = a.chain[:, :, da], b.chain[:, :, db]
        width = row_a.interval(0.68).width
        shift = float(np.median(col_b) - np.median(col_a))
        rows.append(
            {
                "name": name,
                "name_b": name_b,
                "inert": row_a.inert,
                "intervals": [
                    {
                        "level": ia.level,
                        "a": list(ia.unit),
                        "b": list(ib.unit),
                        "width_a": ia.width,
                        "width_b": ib.width,
                        "overlap": interval_overlap(ia.unit, ib.unit),
                    }
                    for ia, ib in zip(row_a.intervals, row_b.intervals, strict=True)
                ],
                "median_a": np.median(col_a),
                "median_b": np.median(col_b),
                "median_shift_in_a_widths": None if width == 0 else shift / width,
                "wasserstein1": wasserstein1(col_a.ravel(), col_b.ravel()),
                "split_half_wasserstein1_a": split_half(col_a),
                "split_half_wasserstein1_b": split_half(col_b),
            }
        )
    largest = max(rows, key=lambda row: row["wasserstein1"], default={"name": None})
    return {
        "a": convergence_summary(a),
        "b": convergence_summary(b),
        "coordinates": rows,
        "largest_wasserstein1_coordinate": largest["name"],
    }


# Benchmarks, checks, confirmations and validation.


def _face(best: Mapping[str, Any], name: str) -> str:
    faces = best.get("on_face")
    return NOT_RECORDED if not isinstance(faces, Mapping) else faces.get(name) or "none"


def _inside(unit: float, interval: Sequence[float]) -> bool:
    return bool(interval[0] <= unit <= interval[1])


def compare_benchmarks(
    a: Inputs, b: Inputs, pairs: Sequence[tuple[str, str]], unaligned: str | None
) -> dict[str, Any]:
    """The best scores and points, over the compared ``pairs`` (``(A's name, B's name)``, each
    looked up on its own side), and the agreement blocks. A pair is constrained in both when A's
    name is constrained on A and B's on B. The distances need the same coordinates on both sides
    (``unaligned`` None, else the pairing's reason why they are not)."""
    best_a, best_b = a.benchmark["best"], b.benchmark["best"]
    rows_a, rows_b = _rows(a), _rows(b)
    constrained_a, constrained_b = set(a.benchmark["constrained"]), set(b.benchmark["constrained"])
    unit_a = np.array([best_a["unit"].number(n) for n, _ in pairs])
    unit_b = np.array([best_b["unit"].number(n) for _, n in pairs])
    keep = np.array([na in constrained_a and nb in constrained_b for na, nb in pairs], dtype=bool)
    score_a, score_b = best_a.number("score"), best_b.number("score")
    scored = math.isfinite(score_a) and math.isfinite(score_b)
    withheld = {}
    if not scored:
        withheld["best points"] = (
            "a side's best run has no score (every evaluation failed), so its point is not compared"
        )
    if a.fit.identity != b.fit.identity:
        withheld["score difference"] = NOT_SAME_FIT
    elif a.benchmark["score_rule"] != b.benchmark["score_rule"]:
        withheld["score difference"] = "the benchmarks' score rules differ"
    if unaligned is not None:
        withheld["distances"] = unaligned
    distances = scored and unaligned is None

    parameters = []
    for i, (name, name_b) in enumerate(pairs):
        row_a, row_b = rows_a[name][1], rows_b[name_b][1]
        shift = float(unit_b[i] - unit_a[i]) if scored else None
        width_a, width_b = row_a.interval(0.68).width, row_b.interval(0.68).width
        phys_a, phys_b = best_a["physical"].number(name), best_b["physical"].number(name_b)
        parameters.append(
            {
                "name": name,
                "name_b": name_b,
                "unit_shift": shift,
                "shift_in_a_widths": None if width_a == 0 or not scored else shift / width_a,
                "shift_in_b_widths": None if width_b == 0 or not scored else shift / width_b,
                "physical_ratio": None if phys_a == 0 or not scored else phys_b / phys_a,
                "a_inside_b_90": _inside(unit_a[i], row_b.interval(0.90).unit) if scored else None,
                "b_inside_a_90": _inside(unit_b[i], row_a.interval(0.90).unit) if scored else None,
                "face_a": _face(best_a, name),
                "face_b": _face(best_b, name_b),
            }
        )
    return {
        "best_key_a": best_a["key"],
        "best_key_b": best_b["key"],
        "score_a": score_a,
        "score_b": score_b,
        "score_difference": None if "score difference" in withheld else score_b - score_a,
        "withheld": withheld,
        "distance_all": float(np.linalg.norm(unit_b - unit_a)) if distances else None,
        "distance_constrained_in_both": (
            float(np.linalg.norm((unit_b - unit_a)[keep])) if distances else None
        ),
        "constrained_in_both": int(keep.sum()),
        "parameters": parameters,
        "agreement_a": a.benchmark["agreement"],
        "agreement_b": b.benchmark["agreement"],
    }


def _by_statistic(records: Sequence[Mapping[str, Any]], key: str) -> dict[str, Any]:
    return {record[key]: record for record in records}


def _paired_statistics(
    a: Sequence[Any],
    b: Sequence[Any],
    key: str,
    fields: Mapping[str, str],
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
            row[label + "_a"], row[label + "_b"] = va, vb
            numbers = label in differenced and all(isinstance(v, (int, float)) for v in (va, vb))
            row[label + "_difference"] = vb - va if numbers else None
        rows.append(row)
    return rows


def _fit_withheld(a: Inputs, b: Inputs) -> dict[str, str]:
    """What a check or confirmation comparison withholds: its differences under two fits."""
    return {} if a.fit.identity == b.fit.identity else {"differences": NOT_SAME_FIT}


def compare_checks(a: Inputs, b: Inputs) -> dict[str, Any]:
    """Each held-back statistic's recorded chi-squared per point and points beyond the sigma
    limit, with the two check definitions' identities and the limits each check used. Statistics
    of definitions of other identities, or under fits of other identities, are not comparable, so
    their values are kept and no difference is given; points beyond the limit are not differenced
    when the limits differ."""
    identities = [i.check["check_definition"]["identity"] for i in (a, b)]
    limits = [
        {k: i.check["check"][k] for k in ("chi2_per_point_limit", "sigma_limit")} for i in (a, b)
    ]
    same = identities[0] == identities[1]
    same_limit = limits[0]["sigma_limit"] == limits[1]["sigma_limit"]
    withheld = _fit_withheld(a, b)
    return {
        "definitions": {"a": identities[0], "b": identities[1], "same": same},
        "limits": {"a": limits[0], "b": limits[1], "same_sigma_limit": same_limit},
        "withheld": withheld,
        "statistics": _paired_statistics(
            a.check["check"]["statistics"],
            b.check["check"]["statistics"],
            "statistic",
            {"chi2_per_point": "chi2_per_point", "points_beyond_sigma_limit": "beyond"},
            (
                ({"chi2_per_point"} | ({"beyond"} if same_limit else set()))
                if same and not withheld
                else ()
            ),
        ),
    }


def compare_confirmations(a: Inputs, b: Inputs) -> dict[str, Any]:
    """Each statistic's largest ``|difference|`` in sigma, with its column, and the rule version
    (absent: 1) and tree-file boxes each confirmation records. Confirmations of other rules or
    boxes, or under fits of other identities, are not comparable, so their values are kept and no
    difference is given."""
    rules = [i.confirm.get("rule_version", 1) for i in (a, b)]
    boxes = [
        {k: {f: i.confirm[k][f] for f in BOX_FIELDS if f in i.confirm[k]} for k in BOXES}
        for i in (a, b)
    ]
    withheld = _fit_withheld(a, b)
    same = rules[0] == rules[1] and boxes[0] == boxes[1] and not withheld
    rows = _paired_statistics(
        a.confirm["statistics"],
        b.confirm["statistics"],
        "statistic",
        {"largest_abs_difference_sigma": "largest_sigma"},
        {"largest_sigma"} if same else (),
    )
    for row in rows:
        for side, inputs in ((A, a), (B, b)):
            found = _by_statistic(inputs.confirm["statistics"], "statistic").get(row["statistic"])
            row["column_" + side] = None if found is None else found.get("largest_column")
    return {
        "rules": {"a": rules[0], "b": rules[1], "same": rules[0] == rules[1]},
        "boxes": {"a": boxes[0], "b": boxes[1], "same": boxes[0] == boxes[1]},
        "withheld": withheld,
        "statistics": rows,
    }


def _validation(document: Mapping[str, Any] | None) -> Any:
    """The emulator validation block a document records, whole, or :data:`NOT_RECORDED`."""
    block = None if document is None else document.get("validation")
    return block if isinstance(block, Mapping) else NOT_RECORDED


# The comparison.


def check_comparable(a: Inputs, b: Inputs, same_parameters: bool) -> None:
    """Refuse two sides that cannot be compared (see the module docstring); their pair grids are
    compared only with ``same_parameters``, the pairing's ``same``.

    Raises:
        CompareError: Naming both files and what differs.
    """

    def refuse(files: tuple[Any, Any], what: str, found: tuple[Any, Any]) -> None:
        raise CompareError(
            f"{files[0]} and {files[1]}: {what} differ ({found[0]!r} against {found[1]!r}); "
            "the two cannot be compared"
        )

    if a.summary.levels != b.summary.levels:
        refuse(
            (a.files["posterior"][0], b.files["posterior"][0]),
            "posterior levels",
            (a.summary.levels, b.summary.levels),
        )
    if same_parameters and (
        not np.array_equal(a.region_npz["pairs"], b.region_npz["pairs"])
        or a.region_npz["grid_inside"].shape != b.region_npz["grid_inside"].shape
    ):
        refuse(
            (a.files["region.npz"][0], b.files["region.npz"][0]),
            "pair grids",
            (a.region_npz["grid_inside"].shape, b.region_npz["grid_inside"].shape),
        )


def compare_document(
    a: Inputs, b: Inputs, correspondence: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """``compare.json``'s content for two loaded sides and an optional correspondence, as
    :func:`load_correspondence` returns it (see the module docstring).

    Raises:
        CompareError: If they cannot be compared.
    """
    pairing = pair_parameters(a, b, correspondence)
    check_comparable(a, b, pairing["same"])
    sides = ((A, a), (B, b))
    files = {
        f"{side}.{tag}": {"file": str(path), "sha256": digest}
        for side, inputs in sides
        for tag, (path, digest) in inputs.files.items()
    }
    if correspondence is not None:
        files["correspondence"] = {k: correspondence[k] for k in ("file", "sha256")}

    def section(tags: Sequence[str], body: Mapping[str, Any]) -> dict[str, Any]:
        cited = (f"{side}.{tag}" for tag in tags for side, _ in sides)
        return {"from": {tag: files[tag] for tag in cited if tag in files}, **body}

    pairs = [(pair.a, pair.b) for pair in pairing["pairs"]]
    inert = [{row.name for row in i.summary.parameters if row.inert} for i in (a, b)]
    coordinates = [*pairs, *((name, name) for name in sorted(inert[0] & inert[1]))]
    document: dict[str, Any] = {
        "format_version": FORMAT_VERSION,
        "note": "every difference is B minus A and every ratio B over A; nothing here is a verdict",
        "files": files,
        "inputs": section(
            ("spec", "fit", "region", "benchmark"),
            {
                side: {
                    "spec_sha256": inputs.spec_sha256,
                    "fit_identity": inputs.fit.identity,
                    "reducer_set_identity": inputs.reducer_identity,
                    "emulator": inputs.region["emulator"],
                    "settings": inputs.region["settings"],
                    "conditioned": inputs.region["conditioned"],
                    "benchmark_settings": (
                        NOT_GIVEN if inputs.benchmark is None else inputs.benchmark["settings"]
                    ),
                }
                for side, inputs in sides
            },
        ),
        "parameters": section(
            ("spec", "posterior"), compare_parameters(a, b, pairing, correspondence)
        ),
        "regions": section(("region", "region.npz"), compare_regions(a, b, pairing["unaligned"])),
        "posteriors": section(("posterior", "draws"), compare_posteriors(a, b, coordinates)),
        "validation": section(
            ("region", "benchmark"),
            {
                side: {
                    "region": _validation(inputs.region),
                    "benchmark": (
                        NOT_GIVEN if inputs.benchmark is None else _validation(inputs.benchmark)
                    ),
                }
                for side, inputs in sides
            },
        ),
    }
    if correspondence is not None:
        document["parameters"]["from"]["correspondence"] = files["correspondence"]
    if a.benchmark is not None:
        document["benchmarks"] = section(
            ("benchmark", "posterior"),
            compare_benchmarks(a, b, pairs, pairing["unaligned"]),
        )
    if a.check is not None:
        document["checks"] = section(("check",), compare_checks(a, b))
    if a.confirm is not None:
        document["confirmations"] = section(("confirm",), compare_confirmations(a, b))
    return plain(document)


# The Markdown.


def cell(value: Any) -> str:
    """A value as written: six significant digits, null as ``n/a``, a list as ``low to high``,
    text in a code span."""
    if value is None:
        return "n/a"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return f"{value:.6g}"
    if isinstance(value, list):
        return " to ".join(cell(v) for v in value)
    return _code(str(value))


def _code(text: str) -> str:
    """``text`` as one code span safe in a table cell: each run of line breaks (``\\r``, ``\\n``)
    with the whitespace around it as one space, ``|`` escaped, and fenced by more backticks than
    any run of them inside it."""
    text = re.sub(r"\s*[\r\n]+\s*", " ", text.strip()).replace("|", "\\|")
    fence = "`" * (max(map(len, re.findall("`+", text)), default=0) + 1)
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return f"{fence}{pad}{text}{pad}{fence}"


def _pick(item: Any, path: str) -> Any:
    for part in path.split("."):
        if item is not None:
            item = item[int(part)] if isinstance(item, list) else item[part]
    return item


def table(items: Sequence[Any], columns: str) -> list[str]:
    """A table with a row per item and a column per ``header=path`` of ``columns`` (``;``
    separated; a bare name is both), the path a dotted key into the item (null below a null)."""
    pairs = []
    for column in columns.split(";"):
        header, _, path = column.partition("=")
        pairs.append((header, path or header))
    return [
        "| " + " | ".join(header.strip() for header, _ in pairs) + " |",
        "|" + "---|" * len(pairs),
        *(
            "| " + " | ".join(cell(_pick(item, path.strip())) for _, path in pairs) + " |"
            for item in items
        ),
        "",
    ]


def _withheld(block: Mapping[str, str]) -> list[str]:
    """The line naming what a section withholds and why (none when it withholds nothing)."""
    if not block:
        return []
    return ["Withheld: " + "; ".join(f"{k} ({why})" for k, why in block.items()) + ".", ""]


def _headline_lines(document: Mapping[str, Any]) -> list[str]:
    """One line per quantity, each with its own noise reference named for what it is."""
    regions, posteriors = document["regions"], document["posteriors"]
    shape, name = regions["shape"], posteriors["largest_wasserstein1_coordinate"]
    largest = next((r for r in posteriors["coordinates"] if r["name"] == name), {})
    label = _labelled([largest])[0]["label"] if largest else name
    converged = "; ".join(
        f"{s.upper()} converged {cell(posteriors[s]['converged'])}, lowest ESS "
        f"{cell(posteriors[s]['lowest_ess'])}"
        for s in (A, B)
    )
    lines = [
        f"- Volume fraction: A {cell(regions['a']['fraction'])}, B "
        f"{cell(regions['b']['fraction'])}, difference {cell(regions['difference'])}; "
        f"reference: the overlap index of the two `95%` volume intervals, "
        f"{cell(regions['interval_overlap'])}.",
        (
            f"- Projected-shape total variation: {shape}."
            if isinstance(shape, str)
            else f"- Projected-shape total variation: median {cell(shape['tv_median'])} over the "
            f"judged pairs; reference: {cell(shape['above_null'])} of {cell(shape['judged'])} "
            f"judged pairs above the pooled null's `95th` percentile "
            f"({cell(shape['not_judged'])} pairs not judged)."
        ),
        f"- Posterior Wasserstein-1, largest: {cell(largest.get('wasserstein1'))} "
        f"({cell(label)}); reference: that coordinate's split-half Wasserstein-1, A "
        f"{cell(largest.get('split_half_wasserstein1_a'))}, B "
        f"{cell(largest.get('split_half_wasserstein1_b'))}, which understates the noise of a "
        f"chain that has not converged ({converged}).",
    ]
    benchmarks = document.get("benchmarks")
    if benchmarks:
        why = benchmarks["withheld"].get("score difference")
        difference = f"withheld ({why})" if why else cell(benchmarks["score_difference"])
        spread = [benchmarks["agreement_" + s].get("spread", NOT_RECORDED) for s in (A, B)]
        lines.append(
            f"- Best score: A {cell(benchmarks['score_a'])}, B {cell(benchmarks['score_b'])}, "
            f"difference {difference}; reference: each side's agreement spread of best scores, "
            f"A {cell(spread[0])}, B {cell(spread[1])}."
        )
    return ["## Headline", "", *lines, ""]


def _labelled(rows: Sequence[Mapping[str, Any]], a: str = "name", b: str = "name_b") -> list:
    """``rows``, each with a ``label``: its A name, then its B name where that differs."""
    return [
        {**row, "label": row[a] if row[b] in (None, row[a]) else f"{row[a]} / {row[b]}"}
        for row in rows
    ]


def _parameters_lines(parameters: Mapping[str, Any]) -> list[str]:
    compared = ", ".join(cell(p["label"]) for p in _labelled(parameters["pairs"], A, B))
    lines = [
        "## Parameters",
        "",
        (
            "Every searched parameter is compared, paired one to one in order."
            if parameters["same"]
            else f"Compared (paired, with equal scale and range; A / B where the names differ): "
            f"{compared or 'none'}."
        ),
        "",
    ]
    correspondence = parameters["correspondence"]
    if correspondence is not None:
        declared = [
            *({**p, "compared": True} for p in parameters["pairs"] if p["reason"] is not None),
            *(
                {"a": r["name"], "b": r["name_b"], "reason": r["reason"], "compared": False}
                for r in parameters["not_compared"]
                if r["reason"] is not None
            ),
        ]
        lines += [
            f"Declared pairs, from {cell(correspondence['file'])} (sha256 "
            f"{cell(correspondence['sha256'])}):",
            "",
            *table(declared, "A=a; B=b; compared; reason"),
        ]
    rows = _labelled(parameters["not_compared"])
    if rows:
        levels = [entry["level"] for entry in (rows[0]["a"] or rows[0]["b"])["intervals"]]
        columns = "parameter (A / B where they differ)=label; not compared because=why"
        for s in (A, B):
            columns += f"; {s.upper()} scale={s}.scale; {s.upper()} range={s}.range" + "".join(
                f"; {s.upper()} at {cell(level)}={s}.intervals.{i}.physical"
                for i, level in enumerate(levels)
            )
        lines += table(rows, columns)
    return lines


def _regions_lines(regions: Mapping[str, Any]) -> list[str]:
    shape, paired = regions["shape"], regions["paired"]
    lines = [
        "## Regions",
        "",
        *table(
            [{"side": s.upper(), **regions[s]} for s in (A, B)],
            "side=side; volume fraction=fraction; count=count; sample=sample; "
            "`95%` interval=interval",
        ),
        f"Difference {cell(regions['difference'])}, ratio {cell(regions['ratio'])}, interval "
        f"overlap {cell(regions['interval_overlap'])}.",
        "",
    ]
    if isinstance(shape, str):
        lines += [f"Projected shapes: {shape}.", ""]
    else:
        lines += [
            f"Projected shapes: {cell(shape['judged'])} pairs judged, "
            f"{cell(shape['not_judged'])} not (a pair is judged when each side's count averages "
            f"at least {cell(shape['min_cell_mean'])} a cell over the cells either side "
            "occupies, since the pooled null is anti-conservative on sparser tables); TV median "
            f"{cell(shape['tv_median'])}, maximum {cell(shape['tv_max'])}; "
            f"{cell(shape['above_null'])} of {cell(shape['judged'])} judged pairs above the "
            "null's `95th` percentile.",
            "",
        ]
    if isinstance(paired, str):
        return [*lines, f"Volumes: {paired}.", ""]
    return [
        *lines,
        f"Volumes paired: Jaccard index {cell(paired['jaccard'])}, difference "
        f"{cell(paired['difference'])}, nominal `95%` binomial interval (the sampling only) "
        f"{cell(paired['interval'])}" + (f" ({paired['reason']})." if paired["reason"] else "."),
        "",
    ]


def _posteriors_lines(posteriors: Mapping[str, Any]) -> list[str]:
    rows = posteriors["coordinates"]
    levels = rows[0]["intervals"] if rows else []
    overlaps = "".join(
        f"; overlap at {cell(v['level'])}=intervals.{i}.overlap" for i, v in enumerate(levels)
    )
    return [
        "## Posteriors",
        "",
        *table(
            [{"side": s.upper(), **posteriors[s]} for s in (A, B)],
            "side=side; stored thinning=stored_thinning; converged=converged; "
            "lowest ESS=lowest_ess",
        ),
        *table(
            _labelled(rows),
            f"coordinate (A / B where they differ)=label; inert=inert{overlaps}; "
            "median shift (A's `68%` widths)=median_shift_in_a_widths; Wasserstein-1=wasserstein1; "
            "split-half Wasserstein-1, A=split_half_wasserstein1_a; "
            "split-half Wasserstein-1, B=split_half_wasserstein1_b",
        ),
    ]


def _agreement_lines(side: str, block: Mapping[str, Any]) -> list[str]:
    """One side's recorded agreement block: a line of its scores and the thresholds they were
    judged by, its null control when it records one, and a table of its constrained parameters."""

    def got(key: str, source: Mapping[str, Any] = block) -> Any:
        return source.get(key, NOT_RECORDED)

    def scores(source: Mapping[str, Any]) -> str:
        values = got("best_scores", source)
        return ", ".join(cell(v) for v in values) if isinstance(values, list) else cell(values)

    # A benchmark written under the absolute score rule records its margin and fraction instead.
    relative = "score_null_fraction" in block
    rule = (
        f"{cell(got('score_null_fraction'))} x the start-batch bests' spread"
        if relative
        else f"margin {cell(got('score_margin'))} + fraction {cell(got('score_fraction'))} x "
        f"the lowest {cell(got('lowest'))}"
    )
    line = (
        f"Side {side.upper()} agreement: best scores {scores(block)}; spread "
        f"{cell(got('spread'))} against {cell(got('allowed'))} ({rule}); scores agree "
        f"{cell(got('scores_agree'))}; agree {cell(got('agree'))}; vacuous "
        f"{cell(got('vacuous'))}."
    )
    null = block.get("null")
    if isinstance(null, Mapping):
        line += f" Null control: best scores {scores(null)}; spread {cell(got('spread', null))}"
        line += (
            "."
            if relative
            else f" against {cell(got('allowed', null))}; scores agree "
            f"{cell(got('scores_agree', null))}."
        )
    parameters = block.get("parameters", [])
    return [
        line,
        "",
        *(
            table(parameters, "parameter=name; spread; width=interval_68_width; agree")
            if parameters
            else []
        ),
    ]


def _benchmarks_lines(benchmarks: Mapping[str, Any]) -> list[str]:
    return [
        "## Benchmarks",
        "",
        f"Best-point distance {cell(benchmarks['distance_all'])} over every searched parameter "
        f"and {cell(benchmarks['distance_constrained_in_both'])} over the "
        f"{cell(benchmarks['constrained_in_both'])} compared parameters constrained in both.",
        "",
        *_withheld(benchmarks["withheld"]),
        *table(
            _labelled(benchmarks["parameters"]),
            "parameter (A / B where they differ)=label; unit shift=unit_shift; "
            "in A's widths=shift_in_a_widths; "
            "in B's widths=shift_in_b_widths; physical ratio=physical_ratio; "
            "A inside B's `90%`=a_inside_b_90; B inside A's `90%`=b_inside_a_90; "
            "face A=face_a; face B=face_b",
        ),
        *(line for s in (A, B) for line in _agreement_lines(s, benchmarks["agreement_" + s])),
    ]


def _checks_lines(checks: Mapping[str, Any]) -> list[str]:
    definitions, limits = checks["definitions"], checks["limits"]
    return [
        "## Held-back checks",
        "",
        (
            "The two check definitions are the same."
            if definitions["same"]
            else f"The two check definitions differ ({cell(definitions['a'])} and "
            f"{cell(definitions['b'])}), so no statistic is differenced."
        ),
        "",
        "Limits (chi-squared per point, sigma): "
        f"A {cell(limits['a']['chi2_per_point_limit'])}, {cell(limits['a']['sigma_limit'])}; "
        f"B {cell(limits['b']['chi2_per_point_limit'])}, {cell(limits['b']['sigma_limit'])}"
        + ("." if limits["same_sigma_limit"] else "; points beyond the limit are not differenced."),
        "",
        *_withheld(checks["withheld"]),
        *table(
            checks["statistics"],
            "statistic=statistic; chi2_per_point_a; chi2_per_point_b; "
            "chi2_per_point_difference; beyond_a; beyond_b; beyond_difference",
        ),
    ]


def _confirmations_lines(confirmations: Mapping[str, Any]) -> list[str]:
    rules, boxes = confirmations["rules"], confirmations["boxes"]

    def files(side: str) -> str:
        return ", ".join(
            f"{k} {cell(v.get('first_file'))} to {cell(v.get('last_file'))} (volume "
            f"{cell(v.get('volume_mpc3_h3'))}, {cell(v.get('n_files'))} of "
            f"{cell(v.get('total_files'))} files)"
            for k, v in boxes[side].items()
        )

    return [
        "## Confirmations",
        "",
        f"Rule A {cell(rules['a'])}, B {cell(rules['b'])}; tree files A {files('a')}, "
        f"B {files('b')}"
        + (
            "."
            if rules["same"] and boxes["same"]
            else "; the largest differences are not differenced."
        ),
        "",
        *_withheld(confirmations["withheld"]),
        *table(
            confirmations["statistics"],
            "statistic=statistic; largest_sigma_a; largest_sigma_b; "
            "largest_sigma_difference; column_a; column_b",
        ),
    ]


def _validation_text(block: Any) -> str:
    """A validation block as one line: its status, its reason, then each record's file, verdict
    and SHA-256."""
    if not isinstance(block, Mapping):
        return block
    records = ", ".join(
        f"{r['file']} {r['verdict']}{' (marginal)' if r['marginal'] else ''} sha256 "
        f"{r['sha256'][:12]}"
        for r in block["records"]
    )
    reason = f" ({block['reason']})" if "reason" in block else ""
    return f"{block['status']}{reason}: {records or 'no records'}"


def compare_markdown(document: Mapping[str, Any]) -> str:
    """``compare.md``: the headline, then one part per section, from ``document`` alone."""
    regions = document["regions"]
    lines = [
        "# Comparison of two calibrations",
        "",
        f"{document['note']}. Volume intervals: {regions['scope']}; {regions['like_for_like']}.",
        "",
        *_headline_lines(document),
        *_parameters_lines(document["parameters"]),
        *_regions_lines(regions),
        *_posteriors_lines(document["posteriors"]),
    ]
    for key, write in (
        ("benchmarks", _benchmarks_lines),
        ("checks", _checks_lines),
        ("confirmations", _confirmations_lines),
    ):
        if key in document:
            lines += write(document[key])
    text = [
        {
            "side": s.upper(),
            **{k: _validation_text(v) for k, v in document["validation"][s].items()},
        }
        for s in (A, B)
    ]
    lines += ["## Validation", "", *table(text, "side=side; region=region; benchmark=benchmark")]
    return "\n".join(lines).rstrip("\n") + "\n"


def json_bytes(document: Mapping[str, Any]) -> bytes:
    return (json.dumps(document, indent=2, allow_nan=False) + "\n").encode("utf-8")


@contextlib.contextmanager
def _store(store: str | Path | None) -> Iterator[None]:
    """:data:`~mimic_bench.calibration_spec.STORE_ENV` set to ``store`` for the block (left as it
    is when ``store`` is None), then restored."""
    previous = os.environ.get(STORE_ENV)
    if store is not None:
        os.environ[STORE_ENV] = str(store)
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop(STORE_ENV, None)
        else:
            os.environ[STORE_ENV] = previous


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
    b_store: str | Path | None = None,
    a_benchmark: Path | None = None,
    b_benchmark: Path | None = None,
    a_check: Path | None = None,
    b_check: Path | None = None,
    a_confirm: Path | None = None,
    b_confirm: Path | None = None,
    correspondence: Path | None = None,
    report: Callable[[str], None] = print,
) -> int:
    """Run ``compare``: write ``compare.json`` and ``compare.md`` to a new ``out``. Returns 0.

    Side B is read with ``b_spec`` and ``b_fit`` (A's when None) and, when ``b_store`` is given,
    with that store in place of its spec's ``store:`` and of any override side A is read with. The
    parameters are paired with the ``correspondence`` file when one is given
    (:func:`load_correspondence`, :func:`pair_parameters`).

    Raises:
        CompareError: For a refused option combination, correspondence file, comparison or ``out``
            (exit 1).
        ReportError, CalibrationSpecError, FitDefinitionError, ExtensionError, MetadataError: As
            :func:`mimic_bench.report_inputs.load_inputs` (exit 1).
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
    declared = None if correspondence is None else load_correspondence(correspondence)
    sides = []
    for spec, fit, store, region, benchmark, check, confirm in (
        (spec_path, fit_path, None, a_region, a_benchmark, a_check, a_confirm),
        (
            b_spec or spec_path,
            b_fit or fit_path,
            b_store,
            b_region,
            b_benchmark,
            b_check,
            b_confirm,
        ),
    ):
        with _store(store):
            sides.append(
                load_inputs(
                    spec,
                    repo_root,
                    fit,
                    region=region,
                    benchmark=benchmark,
                    check=check,
                    confirm=confirm,
                    out=out,
                    out_what="comparison",
                )
            )
    document = compare_document(*sides, declared)
    payloads = {
        COMPARE_JSON: json_bytes(document),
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
