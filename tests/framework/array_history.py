"""
Row rules of the per-snapshot array fixture, checked by the integration test and the distributed gate.

The framework fixture ``test_fixture`` (``process_full_halo`` in ``pre_timestep``) writes ``s + 1``
into element ``s`` of the per-snapshot array of every Type 0 row it processes at snapshot ``s``
(``TestFixtureWriteHistory``) and ``-(s + 1)`` into element ``s`` of every record it creates there
(``TestFixtureCreateRecords``). Inheritance copies the whole galaxy record, so a row written at
output snapshot ``s`` obeys:

- a tree row (``UniqueGalaxyID >= 0``) holds ``k + 1`` in every non-zero element ``k <= s``,
  nothing past ``s``, ``s + 1`` at ``s`` when its Type is 0 and 0 there otherwise;
- a created row (``UniqueGalaxyID < 0``) holds exactly one non-zero element, ``-(c + 1)`` at its
  creation snapshot ``c <= s``.

``tree_row_violations`` and ``created_row_violations`` apply those rules to arrays and are the one
implementation of them; ``check_array_history`` applies them to every output snapshot of a run's
master file. A rule that finds nothing wrong on a row says nothing about it, so a zeroed element or
an all-zero row is a violation, not a pass.
"""

from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

import h5py
import numpy as np

#: The four counts ``check_array_history`` keeps per output snapshot: a record created at s, a tree
#: row written at s, a tree row holding an element written at an earlier snapshot (inheritance),
#: and a record created at an earlier snapshot (inherited).
ARRAY_COUNTS = ("created_at_s", "tree_at_s", "tree_inherited", "created_inherited")

#: The Galaxies columns ``check_array_history`` reads besides the array.
ID_COLUMN, TYPE_COLUMN = "UniqueGalaxyID", "Type"


class RowViolation(NamedTuple):
    """One rule broken by one row (or one element of it)."""

    row: int  # the row's index in the array given to the rule
    kind: str  # the rule broken, worded the same for every row that breaks it
    message: str  # what this row holds


class ArrayHistoryReport(NamedTuple):
    """What ``check_array_history`` found in one run's array."""

    rows_checked: dict[int, int]  # output snapshot -> rows read
    counts: dict[str, dict[int, int]]  # ARRAY_COUNTS name -> output snapshot -> rows counted
    violations: list[str]  # each names the snapshot, the row and the element (or the width)


def tree_row_violations(history, is_central, snap: int) -> list[RowViolation]:
    """Violations of the tree-row rule at output snapshot ``snap``.

    ``history`` is the rows' array, shape ``(rows, width)`` with ``snap < width``; ``is_central``
    marks the rows of Type 0.
    """
    history = np.asarray(history)
    is_central = np.asarray(is_central, dtype=bool)
    expected = np.arange(1, history.shape[1] + 1, dtype=history.dtype)
    found = []
    for row, offset in np.argwhere(history[:, snap + 1 :] != 0):
        k = int(offset) + snap + 1
        found.append(
            RowViolation(
                int(row),
                f"a non-zero element past snapshot {snap}",
                f"element {k} is {float(history[row, k])}, past the snapshot",
            )
        )
    written = history[:, : snap + 1]
    for row, k in np.argwhere((written != 0) & (written != expected[: snap + 1])):
        found.append(
            RowViolation(
                int(row),
                "a non-zero element other than k + 1",
                f"element {k} is {float(history[row, k])}, not {int(k) + 1}",
            )
        )
    at_snap = history[:, snap]
    for row in np.flatnonzero(is_central & (at_snap != snap + 1)):
        found.append(
            RowViolation(
                int(row),
                f"a Type 0 row not holding {snap + 1} at snapshot {snap}",
                f"a Type 0 row holds {float(at_snap[row])} at element {snap}, not {snap + 1}",
            )
        )
    for row in np.flatnonzero(~is_central & (at_snap != 0)):
        found.append(
            RowViolation(
                int(row),
                f"a row of Type other than 0 holding a value at snapshot {snap}",
                f"a row of Type other than 0 holds {float(at_snap[row])} at element {snap}, not 0",
            )
        )
    return sorted(found, key=lambda violation: violation.row)


def created_row_violations(history, snap: int) -> list[RowViolation]:
    """Violations of the created-row rule at output snapshot ``snap``; ``history`` as for
    ``tree_row_violations``."""
    history = np.asarray(history)
    found = []
    for row, values in enumerate(history):
        nonzero = np.flatnonzero(values)
        if len(nonzero) != 1:
            elements = {int(k): float(values[k]) for k in nonzero}
            found.append(
                RowViolation(
                    row,
                    "a created row not holding exactly one non-zero element",
                    f"a created row holds {len(nonzero)} non-zero elements {elements}, not 1",
                )
            )
            continue
        created = int(nonzero[0])
        if created > snap:
            found.append(
                RowViolation(
                    row,
                    f"a created row holding a value past snapshot {snap}",
                    f"element {created} is non-zero, past the snapshot",
                )
            )
        if values[created] != -(created + 1):
            found.append(
                RowViolation(
                    row,
                    "a created row's value other than -(c + 1) at its element c",
                    f"element {created} is {float(values[created])}, not {-(created + 1)}",
                )
            )
    return found


def violation_summary(violations: list[RowViolation]) -> list[str]:
    """One line per rule broken: the number of rows breaking it and the rule, in order of first
    appearance; empty when there is no violation."""
    rows: dict[str, set[int]] = {}
    for violation in violations:
        rows.setdefault(violation.kind, set()).add(violation.row)
    return [f"{len(found)} row(s): {kind}" for kind, found in rows.items()]


def check_array_history(master: Path, snapshots, width: int, field: str) -> ArrayHistoryReport:
    """Check the array ``field`` at every output snapshot of one run against the row rules.

    ``master`` is the run's master file; every ``Snap<NNN>/File*/Galaxies`` table it links is read,
    in group order. At output snapshot s the field's width (the second dimension of its column)
    must be ``width`` with ``s < width``, and every row must obey ``tree_row_violations`` or
    ``created_row_violations``. Every departure is a violation naming the snapshot, the row (its
    index in the snapshot's concatenated tables and its UniqueGalaxyID) and the element; a table
    that lacks a needed column, a snapshot with no table and a missing master are violations too.
    Returns the rows read, the ``ARRAY_COUNTS`` per snapshot and the violations, and emits nothing,
    so it can be called on its own.
    """
    rows_checked: dict[int, int] = {}
    counts: dict[str, dict[int, int]] = {key: {} for key in ARRAY_COUNTS}
    violations: list[str] = []
    if not master.exists():
        violations.append(f"master {master} does not exist")
        return ArrayHistoryReport(rows_checked, counts, violations)
    with h5py.File(master, "r") as handle:
        for snap in snapshots:
            for key in ARRAY_COUNTS:
                counts[key][snap] = 0
            group = handle.get(f"Snap{snap:03d}", {})
            names = sorted(key for key in group if key.startswith("File"))
            if not names:
                violations.append(f"snapshot {snap}: the master holds no File* group")
            row = 0
            for name in names:
                galaxies = group[name].get("Galaxies")
                if galaxies is None:
                    violations.append(f"snapshot {snap}: {name}/Galaxies does not resolve")
                    continue
                absent = [
                    col
                    for col in (ID_COLUMN, TYPE_COLUMN, field)
                    if col not in (galaxies.dtype.names or ())
                ]
                if absent:
                    violations.append(
                        f"snapshot {snap}: {name}/Galaxies has no {', '.join(absent)} column"
                    )
                    row += galaxies.shape[0] if galaxies.shape else 0
                    continue
                uids = galaxies[ID_COLUMN][()]
                history = galaxies[field][()]
                if history.ndim != 2 or history.shape[1] != width or snap >= width:
                    violations.append(
                        f"snapshot {snap}: {name}/Galaxies {field} has shape "
                        f"{history.shape}, expected (rows, {width}) with the snapshot below the "
                        "width"
                    )
                    row += len(uids)
                    continue
                created = uids < 0
                tree = ~created
                is_central = galaxies[TYPE_COLUMN][()] == 0
                tree_at, created_at = np.flatnonzero(tree), np.flatnonzero(created)
                found = [
                    (tree_at[v.row], v)
                    for v in tree_row_violations(history[tree], is_central[tree], snap)
                ] + [(created_at[v.row], v) for v in created_row_violations(history[created], snap)]
                for at, violation in found:
                    violations.append(
                        f"snapshot {snap}, row {row + int(at)} (UniqueGalaxyID {int(uids[at])}): "
                        f"{violation.message}"
                    )
                _count_rows(counts, snap, history, tree, created)
                row += len(uids)
            rows_checked[snap] = row
    return ArrayHistoryReport(rows_checked, counts, violations)


def _count_rows(counts, snap: int, history, tree, created) -> None:
    """Add one table's rows to the ``ARRAY_COUNTS`` of output snapshot ``snap``."""
    expected = np.arange(1, history.shape[1] + 1, dtype=history.dtype)
    earlier = history[tree][:, :snap]
    counts["tree_at_s"][snap] += int((history[tree, snap] == snap + 1).sum())
    counts["tree_inherited"][snap] += int(
        ((earlier == expected[:snap]) & (earlier != 0)).any(axis=1).sum()
    )
    once = created & ((history != 0).sum(axis=1) == 1)
    where = np.argmax(history[once] != 0, axis=1)
    counts["created_at_s"][snap] += int((where == snap).sum())
    counts["created_inherited"][snap] += int((where < snap).sum())
