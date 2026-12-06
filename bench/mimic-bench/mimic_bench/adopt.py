"""The ``adopt`` command: admit a rebuilt ``./mimic`` to a store by re-running a few stored runs.

A run key carries the store's canonical executable SHA-256 (its lineage's origin, see
:mod:`mimic_bench.store_inputs`), so a binary the lineage lists reuses every stored run, record,
region, benchmark and rescore. ``adopt`` lists a new binary (the candidate, the ``./mimic`` on
disk) only after it reproduces stored runs exactly:

1. **Inputs.** The inputs are prepared and hashed, holding the store lock for the whole command.
   SIGINT and SIGTERM are deferred, never raised inside the lock's acquisition: the command
   stops at its next checkpoint, releasing the lock, and writes nothing to ``lineage.json``; once
   the lineage is written the adoption is committed, and only that state decides the outcome. A
   store with no ``lineage.json`` takes, in memory only, the origin its records carry
   (:func:`~mimic_bench.store.inferred_origin`); a store with no recorded run is refused.
2. **Evidence.** From the spec's first design set
   (:func:`~mimic_bench.store_designs.stored_design`), the rows whose run (planned with the
   canonical hash) the ``run`` command would reuse under the current reducer set: a passed latest
   attempt and the reduction with its file. A row whose record holds other run-time inputs is
   refused, naming the role. Of those rows,
   :func:`evidence_rows` takes the lowest and highest on each axis (each searched parameter's
   ``u_<name>`` and, when SubSteps is a range, ``u_SubSteps``) and the row nearest the centre:
   at most ``2 d + 1`` rows.
3. **Runs.** The rows are rebuilt as the proposed set ``adopt-<12 digits>`` under the stored
   design's mapping, and each rebuilt run file must equal the stored row's. They run in a fresh
   trial store, ``<store>/adoptions/<12 digits>-<UTC time>/`` (a numeric suffix when that exists),
   with its own lineage (the candidate its origin), manifest and a copy of the store's tree-file
   hash cache. Every invocation makes a new one and runs its evidence afresh; none is reused or
   deleted. The round requires the candidate hash captured in step 1, so a binary replaced since
   stops it (:class:`~mimic_bench.store_files.PlannedKeysChanged`), and each scratch attempt must
   record that hash.
4. **Comparison.** Each row's stored reduction and its scratch reduction must hold the same
   ``run`` block and ``statistics``, value for value as JSON text (bit for bit, NaN as null); the
   ``run`` block is compared apart from the statistics, whatever they are named. Per statistic
   the number of values compared (every number of its document, the spec's constants such as
   bin edges included), the number of finite values the runs produced (its column transform's
   values, which the emulator trains on; for a kind without a column transform, the finite
   numbers of its stored documents) and the largest absolute difference are printed, whatever
   the outcome, before any refusal. A difference is refused, naming the statistic (or the run
   block), the field and the index, both values and the largest absolute and relative
   differences; a statistic whose runs produced no finite value is refused as showing nothing.
5. **Lineage.** Only then is ``lineage.json`` written: the candidate appended as an ``adopted``
   member with its evidence (on a store with no lineage, the inferred origin and the member in one
   write). A candidate already a member is re-verified and nothing is recorded.

The evidence shows that the candidate reproduces what the spec's statistics retain at the rows
re-run, not that its whole output is the same.

Exit status: 0 adopted, or already a member and verified; 1 refused (:class:`AdoptError`, or
another refused input); 2 a failed or interrupted evidence run, or a binary replaced during the
command (:class:`~mimic_bench.store_files.StoreError`).

Usage:
    status = adopt_command(spec_path, repo_root, workers=8)
"""

from __future__ import annotations

import contextlib
import datetime
import json
import math
import shutil
import signal
import threading
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from mimic_bench import store_files
from mimic_bench.calibration_spec import CalibrationSpec, load_calibration_spec
from mimic_bench.design import SUBSTEPS_DRAWN_COLUMN, SUBSTEPS_UNIT_COLUMN, proposed_design
from mimic_bench.environment import environment
from mimic_bench.extensions import COLUMN_TRANSFORM, ExtensionError
from mimic_bench.reduction import reducer_set_identity
from mimic_bench.store import (
    EXIT_OK,
    KEY_FAILED,
    RECORD,
    REDUCTIONS,
    RUN_TIMEOUT_S,
    RoundSet,
    StoreCommand,
    check_run_arguments,
    inferred_origin,
    load_record,
    malformed_record,
    plan_runs,
    recorded_executables,
    run_round,
)
from mimic_bench.store_designs import stored_design
from mimic_bench.store_files import RUNS, StoreError, StoreLock, write_atomic
from mimic_bench.store_inputs import (
    ADOPTED,
    INPUTS_HASH_CACHE,
    LINEAGE,
    ORIGIN,
    Lineage,
    changed_run_inputs,
    describe_run_inputs,
    lineage_bytes,
    prepare_inputs,
)
from mimic_bench.training import TrainingError, statistic_columns_of

ADOPTIONS = "adoptions"
"""The directory under the store holding one trial store per ``adopt`` invocation."""


class AdoptError(ValueError):
    """An adoption refused: the candidate's output differs, the evidence cannot be chosen or
    rebuilt, a statistic's column transform cannot read its stored reduction, or a statistic's
    runs produced no finite value (no finite column value, or for a kind without a column
    transform no finite number in its stored documents). Nothing is written to
    ``lineage.json``. Exit status 1."""


def evidence_rows(table: Sequence[tuple[str, Sequence[float]]]) -> list[str]:
    """The evidence rows of a table of ``(row id, coordinates)``: on each axis the row with the
    lowest and the row with the highest value, and the row nearest ``0.5`` on every axis
    (Euclidean distance), each tie going to the lowest row id; without repeats, in table order."""
    if not table:
        return []
    chosen = set()
    for axis in range(len(table[0][1])):
        chosen.add(min(table, key=lambda row: (row[1][axis], row[0]))[0])
        chosen.add(min(table, key=lambda row: (-row[1][axis], row[0]))[0])
    centre = [0.5] * len(table[0][1])
    chosen.add(min(table, key=lambda row: (math.dist(row[1], centre), row[0]))[0])
    return [row_id for row_id, _ in table if row_id in chosen]


@dataclass
class _Compared:
    """One statistic's comparison over the evidence.

    Attributes:
        count: Values compared: every number and null of the document, constants included.
        finite: Of those, values finite in the stored document.
        produced: Finite column values of the stored runs (the statistic's column transform's
            values): what the runs produced, not what the spec fixes; for a kind without a
            column transform, ``finite``.
        columns: Whether the statistic's kind has a column transform.
        transform_error: Why its column transform could not read a stored reduction, or None.
        max_abs, max_rel: The largest absolute and relative differences of the finite values.
        first: The first difference found, described, or None.
        first_key: The stored run key of the first difference, or None.
    """

    count: int = 0
    finite: int = 0
    produced: int = 0
    columns: bool = True
    transform_error: str | None = None
    max_abs: float = 0.0
    max_rel: float = 0.0
    first: str | None = None
    first_key: str | None = None


def _leaves(stored: Any, scratch: Any, path: tuple = ()) -> Any:
    """Each pair of values at the same path of two JSON documents; where their shapes differ (other
    keys, lengths or types), the two values there."""
    if isinstance(stored, dict) and isinstance(scratch, dict) and set(stored) == set(scratch):
        for key in stored:
            yield from _leaves(stored[key], scratch[key], (*path, key))
    elif isinstance(stored, list) and isinstance(scratch, list) and len(stored) == len(scratch):
        for index, pair in enumerate(zip(stored, scratch, strict=True)):
            yield from _leaves(*pair, (*path, index))
    else:
        yield path, stored, scratch


def _is_number(value: Any) -> bool:
    """Whether a JSON value is a number or null (a NaN as stored)."""
    return value is None or (isinstance(value, (int, float)) and not isinstance(value, bool))


def _compare(compared: _Compared, stored: Any, scratch: Any, row_id: str, key: str) -> None:
    """Compare one evidence row's stored and scratch values of one statistic, as JSON text,
    value by value, into ``compared``."""
    for path, old, new in _leaves(stored, scratch):
        if _is_number(old) and _is_number(new):
            compared.count += 1
            compared.finite += old is not None
            if old is not None and new is not None:
                difference = abs(new - old)
                compared.max_abs = max(compared.max_abs, float(difference))
                if difference:
                    compared.max_rel = max(compared.max_rel, difference / max(abs(old), abs(new)))
        if compared.first is None and json.dumps(old) != json.dumps(new):
            field = path[0] if path else None
            index = ", ".join(str(part) for part in path[1:]) or None
            compared.first = (
                f"field {field}, index {index} (row {row_id}, run key {key}): stored "
                f"{json.dumps(old)}, the candidate gives {json.dumps(new)}"
            )
            compared.first_key = key


def _read_reduction(path: Path) -> dict:
    """A stored reduction's document.

    Raises:
        StoreError: If it cannot be read or is not a JSON object.
    """
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise StoreError(f"{path}: cannot read the reduction ({exc})") from exc
    if not isinstance(document, dict):
        raise StoreError(f"{path}: the reduction is not a JSON object")
    return document


def adopt_command(
    spec_path: Path,
    repo_root: Path,
    *,
    workers: int = 8,
    timeout_s: float = RUN_TIMEOUT_S,
    report: Callable[[str], None] = print,
) -> int:
    """Run the ``adopt`` command (see the module docstring) for the ``./mimic`` of ``repo_root``.

    Args:
        spec_path: The calibration spec.
        repo_root: The Mimic checkout the spec is loaded against and whose ``./mimic`` is the
            candidate.
        workers: Evidence runs at once.
        timeout_s: Seconds one evidence run may take.
        report: Where progress lines and the per-statistic comparison go.

    Returns:
        0 when the candidate is adopted, or is already a member and reproduces the stored runs.

    Raises:
        AdoptError: If the store holds no run, no row of the first design set is eligible, a
            row's record holds other run-time inputs, a rebuilt run file differs from the stored
            row's, the output differs, a statistic's column transform cannot read its stored
            reduction, or a statistic's runs produced no finite value (see :class:`AdoptError`).
        CalibrationSpecError, MetadataError, ExtensionError, SobolDesignError, StoreLockedError,
            TreeLayoutError: As the ``run`` command refuses them (exit 1).
        StoreError: If a check before the evidence fails, an evidence run fails or is
            interrupted, the binary changes during the command (:class:`PlannedKeysChanged` among
            them), or a scratch record does not carry the candidate's hash (exit 2).
        KeyboardInterrupt: If SIGINT or SIGTERM arrived before the lineage was written (raised at
            the next checkpoint, with the store lock released; nothing was published).
    """
    check_run_arguments(workers, timeout_s, None)
    spec = load_calibration_spec(Path(spec_path), Path(repo_root))
    if not spec.store.is_dir():
        raise AdoptError(f"{spec.store}: the spec's run store does not exist, so it holds no run")
    signals: list[int] = []

    def checkpoint() -> None:
        """Stop here if a signal arrived: the handler only records it, so no signal unwinds
        the lock's acquisition or the lineage's write."""
        if signals:
            raise KeyboardInterrupt

    previous: dict[int, Any] = {}
    if threading.current_thread() is threading.main_thread():
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous[signum] = signal.signal(signum, lambda number, _: signals.append(number))
    try:
        with StoreLock(spec.store):
            return _adopt_locked(spec, workers, timeout_s, report, checkpoint)
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


def _adopt_locked(
    spec: CalibrationSpec,
    workers: int,
    timeout_s: float,
    report: Callable[[str], None],
    checkpoint: Callable[[], None],
) -> int:
    """The body of :func:`adopt_command`, with the store locked; ``checkpoint`` raises
    ``KeyboardInterrupt`` once a signal has arrived, and is called before the lineage is written,
    never after."""
    checkpoint()
    store = spec.store
    inputs = prepare_inputs(spec, store / INPUTS_HASH_CACHE)
    candidate = inputs.binary_sha256
    lineage = inputs.lineage
    if lineage is None:
        counts = recorded_executables(store)
        if not counts:
            raise AdoptError(f"{store}: the store holds no recorded run to adopt the binary to")
        origin = inferred_origin(store, candidate, adopting=True, counts=counts)
        lineage = Lineage(({"sha256": origin, "role": ORIGIN, "utc": store_files._utc_now()},))
        inputs = replace(inputs, lineage=lineage)
    identity = reducer_set_identity(spec, inputs.helpers)
    checkpoint()

    # The evidence: eligible rows of the first design set, planned with the canonical hash.
    set_name = spec.design.sets[0].name
    design = stored_design(spec, store, set_name)
    planned = plan_runs(spec, inputs.template, design, lineage.origin, inputs.inputs_sha256)
    run_of = {row_id: entry for entry in planned for _, row_id in entry.rows}
    eligible = []
    for row in design.rows:
        key = run_of[row.row_id].key
        record, _ = load_record(store, key)
        if record is None or malformed_record(store, key, record) is not None:
            continue
        reduction = store / RUNS / key / REDUCTIONS / f"{identity}.json"
        # The run command's reuse rule (StoreCommand.process).
        if not (
            StoreCommand._run_passed(record)
            and identity in record.get("reductions", {})
            and reduction.is_file()
        ):
            continue
        changes = changed_run_inputs(record, inputs.run_inputs)
        if changes:
            raise AdoptError(
                f"{store / RUNS / key / RECORD}: row {row.row_id}'s run was made under other "
                f"run-time inputs ({describe_run_inputs(changes)}), so it cannot be evidence: "
                "restore the file"
            )
        eligible.append(row)
    if not eligible:
        raise AdoptError(
            f"{store}: no row of the first design set {set_name!r} has a verified run reduced "
            f"under reducer set {identity[:12]}, so there is no evidence: run the set under this "
            "reducer set with a binary of the store's lineage first (`run` refuses any other)"
        )
    axes = [f"u_{parameter.name}" for parameter in spec.parameters.searched]
    drawn = []
    if spec.substeps is not None and spec.substeps.range is not None:
        axes.append(SUBSTEPS_UNIT_COLUMN)
        drawn.append(SUBSTEPS_DRAWN_COLUMN)
    chosen = set(evidence_rows([(r.row_id, [float(r.value(a)) for a in axes]) for r in eligible]))
    rows = [row for row in eligible if row.row_id in chosen]

    # The rows rebuilt as a proposed set, each run file the stored row's.
    name = f"adopt-{candidate[:12]}"
    units = [
        [float(row.value(f"u_{p.name}")) for p in spec.parameters.searched]
        + [float(row.value(column)) for column in drawn]
        for row in rows
    ]
    proposed = proposed_design(spec, name, units, 0, design.mapping)
    rebuilt = plan_runs(spec, inputs.template, proposed, candidate, inputs.inputs_sha256)
    document_of = {row_id: entry.document for entry in rebuilt for _, row_id in entry.rows}
    for row, new in zip(rows, proposed.rows, strict=True):
        if document_of[new.row_id] != run_of[row.row_id].document:
            raise AdoptError(
                f"set {set_name!r} row {row.row_id} (run key {run_of[row.row_id].key}): its "
                f"rebuilt run file differs from the stored row's, so the evidence cannot be run"
            )

    checkpoint()
    trial = _trial_directory(store, candidate)
    report(
        f"adopt {candidate[:12]} into store {store} (origin {lineage.origin[:12]}): {len(rows)} "
        f"evidence rows of {len(eligible)} eligible in set {set_name!r}, trial {trial}"
    )
    if (store / INPUTS_HASH_CACHE).is_file():
        shutil.copyfile(store / INPUTS_HASH_CACHE, trial / INPUTS_HASH_CACHE)
    keys = [run_of[row.row_id].key for row in rows]
    provenance = {"source": str(store), "set": set_name, "rows": [r.row_id for r in rows]}
    result = run_round(
        replace(spec, store=trial),
        [RoundSet(name, proposed, {**provenance, "keys": keys, "candidate": candidate})],
        workers=workers,
        timeout_s=timeout_s,
        expected_planned_with={
            "executable_sha256": candidate,
            "inputs_sha256": inputs.inputs_sha256,
            "reducer_set_identity": identity,
        },
        expected_run_inputs=inputs.run_inputs,
        report=report,
    )
    ran = result.sets[name]
    if result.interrupted or result.status != EXIT_OK:
        failed = [o.reason or o.outcome for o in result.keys.values() if o.outcome == KEY_FAILED]
        why = "interrupted" if result.interrupted else "; ".join([*result.errors, *failed])
        raise StoreError(f"{trial}: the evidence runs did not all pass ({why}); nothing recorded")
    scratch_keys = [key for _, key in ran.rows]
    for key in scratch_keys:
        attempts = (load_record(trial, key)[0] or {}).get("attempts") or [{}]
        if any(attempt.get("executable_sha256") != candidate for attempt in attempts):
            raise StoreError(
                f"{trial / RUNS / key / RECORD}: the evidence run was not made by the candidate "
                f"{candidate[:12]}; nothing recorded"
            )

    run_block, compared = _compare_evidence(
        spec, store, trial, identity, rows, keys, scratch_keys, report
    )
    _refuse_differences(store, trial, candidate, identity, run_block, compared)
    if candidate in lineage:
        checkpoint()
        report(f"adopt: {candidate[:12]} is a member of the lineage and reproduces its runs")
        return EXIT_OK
    first = load_record(trial, scratch_keys[0])[0] or {}
    bench = environment()
    member = {
        "sha256": candidate,
        "role": ADOPTED,
        "utc": store_files._utc_now(),
        "git_commit": first.get("git_commit"),
        "version": first.get("version"),
        "adoption": {
            "evidence": {**provenance, "keys": keys},
            "statistics": {
                label: {
                    "compared": entry.count,
                    "finite_column_values": entry.produced,
                    "max_abs_difference": entry.max_abs,
                }
                for label, entry in compared.items()
            },
            "reducer_set_identity": identity,
            "run_inputs": dict(inputs.run_inputs),
            "bench": {
                "commit": (bench.get("bench") or {}).get("commit"),
                "libraries": bench.get("libraries"),
                "platform": (bench.get("python") or {}).get("platform"),
            },
        },
    }
    data = lineage_bytes(Lineage((*lineage.members, member)))
    checkpoint()  # the last: only the atomic write follows
    write_atomic(store / LINEAGE, data)
    # Committed: a failure to report it, or a signal now, does not undo the adoption.
    with contextlib.suppress(Exception):
        report(
            f"adopt: {candidate[:12]} adopted into the store's lineage "
            f"(origin {lineage.origin[:12]})"
        )
    return EXIT_OK


def _trial_directory(store: Path, candidate: str) -> Path:
    """A new trial store ``<store>/adoptions/<candidate 12 digits>-<UTC time>``, created
    exclusively; a numeric suffix is added when that exists (the time has second precision)."""
    adoptions = store / ADOPTIONS
    adoptions.mkdir(exist_ok=True)
    utc = datetime.datetime.fromisoformat(store_files._utc_now())
    base = f"{candidate[:12]}-{utc.strftime('%Y%m%dT%H%M%SZ')}"
    path, suffix = adoptions / base, 0
    while True:
        try:
            path.mkdir()
            return path
        except FileExistsError:
            suffix += 1
            path = adoptions / f"{base}-{suffix}"


def _compare_evidence(
    spec: CalibrationSpec,
    store: Path,
    trial: Path,
    identity: str,
    rows: Sequence[Any],
    keys: Sequence[str],
    scratch_keys: Sequence[str],
    report: Callable[[str], None],
) -> tuple[_Compared, dict[str, _Compared]]:
    """Compare each evidence row's stored and scratch reductions: the ``run`` block apart, then
    each statistic, counting the finite column values each stored statistic gives through its
    column transform; print each statistic's counts and largest absolute difference, and return
    the run block's comparison and the statistics' by name.

    A column transform that cannot read a stored reduction is recorded on its statistic
    (refused by :func:`_refuse_differences`, after the read-out).
    """
    run_block = _Compared()
    compared: dict[str, _Compared] = {}
    for row, key, scratch_key in zip(rows, keys, scratch_keys, strict=True):
        stored = _read_reduction(store / RUNS / key / REDUCTIONS / f"{identity}.json")
        scratch = _read_reduction(trial / RUNS / scratch_key / REDUCTIONS / f"{identity}.json")
        _compare(run_block, stored.get("run"), scratch.get("run"), row.row_id, key)
        statistics = stored.get("statistics") or {}
        scratch_statistics = scratch.get("statistics") or {}
        for label in dict.fromkeys([*statistics, *scratch_statistics]):
            entry = compared.setdefault(label, _Compared())
            _compare(entry, statistics.get(label), scratch_statistics.get(label), row.row_id, key)
        for statistic in spec.statistics:
            entry = compared.setdefault(statistic.name, _Compared())
            entry.columns = spec.registry.has(COLUMN_TRANSFORM, statistic.kind)
            if not entry.columns or not isinstance(statistics.get(statistic.name), dict):
                continue
            try:
                columns = statistic_columns_of(spec, statistic, statistics[statistic.name])
            except (TrainingError, ExtensionError) as exc:
                entry.transform_error = entry.transform_error or f"row {row.row_id}: {exc}"
                continue
            entry.produced += sum(1 for column in columns if math.isfinite(column.y))
    for label, entry in compared.items():
        if not entry.columns:
            entry.produced = entry.finite
        produced = (
            "finite column values produced"
            if entry.columns
            else "finite stored values produced (its kind has no column transform)"
        )
        report(
            f"adopt: statistic {label}: {entry.count} values compared (every number of its "
            f"document, constants included), {entry.produced} {produced}, largest absolute "
            f"difference {entry.max_abs!r}"
        )
    return run_block, compared


def _refuse_differences(
    store: Path,
    trial: Path,
    candidate: str,
    identity: str,
    run_block: _Compared,
    compared: Mapping[str, _Compared],
) -> None:
    """Refuse a difference in the ``run`` block or any statistic, then a statistic whose column
    transform could not read a stored reduction, then one whose runs produced no finite value.

    Raises:
        AdoptError: Naming the statistic, the field and the index, both values and the largest
            differences, and the libraries when the stored reduction's differ from this
            process's; or naming the statistic whose transform failed, or the vacuous one.
    """
    for what, entry in [("the run block", run_block)] + [
        (f"statistic {label}", entry) for label, entry in compared.items()
    ]:
        if entry.first is None:
            continue
        stored = _read_reduction(store / RUNS / entry.first_key / REDUCTIONS / f"{identity}.json")
        recorded = (stored.get("environment") or {}).get("libraries")
        libraries = (
            f"; the stored reduction was made with libraries {recorded}, this process has "
            f"{environment().get('libraries')}"
            if recorded is not None and recorded != environment().get("libraries")
            else ""
        )
        raise AdoptError(
            f"{store}: the model's output changed: {what}, {entry.first}; largest absolute "
            f"difference {entry.max_abs!r}, largest relative difference {entry.max_rel!r}, so "
            f"the store cannot adopt the binary {candidate[:12]} (its evidence is in {trial})"
            f"{libraries}"
        )
    for label, entry in compared.items():
        if entry.transform_error is not None:
            raise AdoptError(
                f"{store}: statistic {label}: its column transform cannot read a stored "
                f"reduction ({entry.transform_error}), so the store cannot adopt the binary "
                f"{candidate[:12]}"
            )
    for label, entry in compared.items():
        if entry.produced == 0:
            raise AdoptError(
                f"{store}: statistic {label}: its evidence runs produced no finite value, "
                f"so its equality shows nothing: the store cannot adopt the binary "
                f"{candidate[:12]}"
            )
