#!/usr/bin/env python3
"""
Galaxy-count comparison of the benchmark matrix

Validates: scripts/benchmark_matrix.py compares ``galaxies_written`` between rows that differ only
in their rank count, against the successful row of the lowest rank count, and leaves failed rows
alone. The rows are made up: nothing is built or run.
"""

import sys
from pathlib import Path

# Add framework and the scripts directory to the path
sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from benchmark_matrix import MISMATCH_PREFIX, check_galaxy_counts  # noqa: E402
from framework import run_test_suite  # noqa: E402


def make_row(ranks, galaxies, status="ok", **changes):
    """A summary row holding only the columns the comparison reads."""
    row = {
        "model": "halos-only",
        "simulation": "mini-millennium",
        "output_mode": "final",
        "first_file": 0,
        "last_file": 7,
        "ranks": ranks,
        "galaxies_written": galaxies,
        "status": status,
    }
    row.update(changes)
    return row


def test_equal_counts_are_ok():
    """
    Test that rows with equal counts stay ok.

    Expected: every status is ``ok``.
    Validates: check_galaxy_counts() (scripts/benchmark_matrix.py).
    """
    rows = [make_row(1, 100), make_row(2, 100), make_row(4, 100)]
    check_galaxy_counts(rows)
    assert [row["status"] for row in rows] == ["ok", "ok", "ok"]


def test_unequal_counts_are_marked_against_the_lowest_rank_count():
    """
    Test that a row differing from the lowest rank count's row is marked, whatever order they ran
    in, including when the lowest rank count runs last and clears an earlier mark.

    Expected: the mismatched row's status names both counts and the reference rank count; the
    reference and the rows equal to it are ``ok``.
    Validates: check_galaxy_counts() (scripts/benchmark_matrix.py).
    """
    rows = [make_row(4, 99), make_row(2, 100)]
    check_galaxy_counts(rows)  # ranks=2 is the reference so far
    assert rows[0]["status"].startswith(MISMATCH_PREFIX), rows[0]["status"]
    assert rows[1]["status"] == "ok"

    rows.append(make_row(1, 99))  # the true reference agrees with ranks=4, not ranks=2
    check_galaxy_counts(rows)
    assert rows[0]["status"] == "ok"
    assert rows[1]["status"] == f"{MISMATCH_PREFIX}galaxies_written 100, but 99 at ranks=1"
    assert rows[2]["status"] == "ok"


def test_failed_rows_keep_their_status_and_are_not_compared():
    """
    Test that a failed row is neither compared nor used as the reference.

    Expected: its status is unchanged, and the lowest *successful* rank count is the reference.
    Validates: check_galaxy_counts() (scripts/benchmark_matrix.py).
    """
    failure = "failed: benchmark_mimic.sh exit 1"
    rows = [make_row(1, "", status=failure), make_row(2, 100), make_row(4, 100)]
    check_galaxy_counts(rows)
    assert [row["status"] for row in rows] == [failure, "ok", "ok"]


def test_rows_differing_in_more_than_ranks_are_not_compared():
    """
    Test that only rows with the same model, simulation, output mode and file range compare.

    Expected: every row stays ``ok`` although their counts differ.
    Validates: check_galaxy_counts() (scripts/benchmark_matrix.py).
    """
    rows = [
        make_row(1, 100),
        make_row(2, 1, model="sage16"),
        make_row(2, 2, simulation="mini-millennium-horizontal", first_file="", last_file=""),
        make_row(2, 3, output_mode="all"),
        make_row(2, 4, last_file=3),
    ]
    check_galaxy_counts(rows)
    assert [row["status"] for row in rows] == ["ok"] * len(rows)


def main():
    """Run this file's tests via the shared framework runner."""
    return run_test_suite(
        [
            test_equal_counts_are_ok,
            test_unequal_counts_are_marked_against_the_lowest_rank_count,
            test_failed_rows_keep_their_status_and_are_not_compared,
            test_rows_differing_in_more_than_ranks_are_not_compared,
        ],
        "Benchmark Matrix (test_benchmark_matrix.py)",
    )


if __name__ == "__main__":
    sys.exit(main())
