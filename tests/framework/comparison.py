"""Comprehensive halo-by-halo comparison between two Mimic outputs.

Used by the format-equivalence and committed-baseline tests; general enough
for any two structured halo arrays (binary vs HDF5, run vs baseline).
"""

from io import StringIO
from typing import NamedTuple

import numpy as np

from .runner import GREEN, NC, YELLOW


def _write_ranked_mismatches(
    report, prop_name, keys, line_at, summary, marker="❌", kind="mismatches", color=""
):
    """Write a property's diff block, worst (largest diff) first.

    Args:
        keys: list of sort keys, one per diff in this band for this property. The diffs are
            ordered by descending key (ties in their given order), independent of halo ordering,
            so a small count of large diffs is never hidden behind low-id small diffs.
        line_at: ``line_at(k)`` renders the diff ``keys[k]`` as one report line; it is called
            only for the lines shown.
        summary: trailing summary line (already indented) describing the full set.
        marker/kind/color: presentation only. Defaults render a hard ❌ failure;
            callers pass a yellow ⚠️ variant for relaxed-tolerance warnings.
    """
    reset = NC if color else ""
    order = sorted(range(len(keys)), key=keys.__getitem__, reverse=True)
    shown = min(10, len(order))
    report.write(
        f"\n{color}{marker} Property '{prop_name}' {kind} "
        f"(showing worst {shown} of {len(order)} by descending diff):{reset}\n"
    )
    for k in order[:10]:
        report.write(f"  {color}{line_at(k)}{reset}\n")
    if len(order) > 10:
        report.write(f"  ... and {len(order) - 10} more\n")
    report.write(summary + "\n")


def _classify_float_diffs(a, b, rtol, warn_rtol, atol):
    """Split 1-D float arrays into failing and warning index sets.

    Returns (fail_idx, warn_idx):
      fail_idx: not close at the effective (possibly relaxed) rtol -> these fail.
      warn_idx: close at rtol but NOT at the stricter warn_rtol -> tolerated by
                the relaxed gate yet still outside the strict baseline tolerance.
    When warn_rtol is None or not stricter than rtol there is no warning band.

    The absolute floor ``atol`` (numpy's |a-b| <= atol + rtol*|b|) keeps
    near-zero "dust" values -- where |b| is at the floating-point noise floor --
    from producing meaningless huge ratios in both the fail and warn bands.
    """
    close_eff = np.isclose(a, b, rtol=rtol, atol=atol, equal_nan=False)
    fail_idx = np.where(~close_eff)[0]
    if warn_rtol is None or warn_rtol >= rtol:
        warn_idx = np.empty(0, dtype=int)
    else:
        close_strict = np.isclose(a, b, rtol=warn_rtol, atol=atol, equal_nan=False)
        warn_idx = np.where(close_eff & ~close_strict)[0]
    return fail_idx, warn_idx


def _rel_diffs(v1, v2):
    """Relative difference of each element of ``v1`` from ``v2``; |v1| where ``v2`` is zero."""
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(v2 == 0.0, np.abs(v1), np.abs(v1 - v2) / np.abs(v2))


class _Band(NamedTuple):
    """The differing float elements of one property in one band, as parallel arrays.

    The elements are pooled across the property's columns in column order, rows ascending within
    a column; ``rel`` is each element's relative difference, the key it is ranked by.
    """

    columns: np.ndarray
    rows: np.ndarray
    v1: np.ndarray
    v2: np.ndarray
    rel: np.ndarray

    @property
    def size(self):
        """Number of elements in the band."""
        return len(self.rel)


def _pooled(parts):
    """Pool per-column (columns, rows, v1, v2, rel) tuples into one ``_Band``, in column order."""
    if not parts:
        return _Band(*(np.empty(0) for _ in _Band._fields))
    columns, rows, v1, v2, rel = (np.concatenate(arrays) for arrays in zip(*parts, strict=True))
    return _Band(columns, rows, v1, v2, rel)


def _float_bands(a, b, rtol, warn_rtol, atol):
    """Classify every element of two float arrays into a failing and a warning ``_Band``.

    A 1-D array is one column and a 2-D array is judged column by column, each column exactly as
    a scalar float field is (``_classify_float_diffs``), so an element fails, warns or passes at
    the same ``rtol``, ``warn_rtol`` and ``atol`` whatever the width.

    Returns (fail, warn).
    """
    fail_parts = []
    warn_parts = []
    for column in range(1 if a.ndim == 1 else a.shape[1]):
        c1 = a if a.ndim == 1 else a[:, column]
        c2 = b if b.ndim == 1 else b[:, column]
        fail_idx, warn_idx = _classify_float_diffs(c1, c2, rtol, warn_rtol, atol)
        for parts, rows in ((fail_parts, fail_idx), (warn_parts, warn_idx)):
            v1, v2 = c1[rows], c2[rows]
            parts.append((np.full(len(rows), column), rows, v1, v2, _rel_diffs(v1, v2)))
    return _pooled(fail_parts), _pooled(warn_parts)


def _write_float_band(report, prop_name, band, describe, summary, **presentation):
    """Write one float band as ``_write_ranked_mismatches`` does, ranked by relative difference.

    ``describe(column, row, v1, v2, rel_diff)`` renders one element.
    """
    columns, rows, v1, v2, rel = band
    _write_ranked_mismatches(
        report,
        prop_name,
        rel.tolist(),
        lambda k: describe(columns[k], rows[k], v1[k], v2[k], rel[k]),
        summary,
        **presentation,
    )


def _write_int_diffs(report, prop_name, a, b, differing, describe, summary):
    """Write the differing elements of two integer arrays, ranked by the size of the gap.

    ``differing`` is the ``np.nonzero`` index tuple of the elements that differ; ``describe(
    position, v1, v2)`` renders one of them, ``position`` being its row, or (row, column) in a
    2-D array.
    """
    v1, v2 = a[differing], b[differing]
    _write_ranked_mismatches(
        report,
        prop_name,
        [abs(int(x) - int(y)) for x, y in zip(v1, v2, strict=True)],
        lambda k: describe(tuple(int(axis[k]) for axis in differing), v1[k], v2[k]),
        summary,
    )


def compare_halos_comprehensive(
    halos1,
    halos2,
    label1="dataset1",
    label2="dataset2",
    rtol=1e-6,
    properties_to_compare=None,
    warn_rtol=None,
    atol=0.0,
):
    """
    Comprehensive comparison of all properties for all halos between two datasets.

    Compares every property of every halo, using appropriate comparison methods:
    - Integers: Exact match required
    - Floats: Relative tolerance (default 1e-6)
    - Arrays (a second dimension of any width, such as a vector or a per-snapshot property):
      every element compared, float elements as scalar floats are and integer elements exactly;
      failures and warnings are pooled across the columns and listed worst-first as
      "Halo {row} [{column}]: ..."
    - Sentinels: Must match exactly (e.g., -1 for unset values)

    A property whose shape differs between the two datasets (two widths, or a second dimension
    on one side only) fails without any of its elements being compared, and the report names
    both shapes. A field with a third dimension is outside this function's domain.

    Args:
        halos1: First halo array (numpy recarray)
        halos2: Second halo array (numpy recarray)
        label1: Descriptive label for first dataset (e.g., "test")
        label2: Descriptive label for second dataset (e.g., "baseline")
        rtol: Relative tolerance for floating-point comparisons (default 1e-6).
              This is the gate: diffs beyond it fail the comparison.
        properties_to_compare: Optional set of property names to compare.
                             If None, compares all common properties.
                             If provided, only compares properties in this set.
        warn_rtol: Optional stricter tolerance. When the gate (rtol) has been
              relaxed above this value, float diffs that pass rtol but exceed
              warn_rtol are surfaced as yellow warnings (worst-first, top 10)
              without failing the comparison. None disables the warning band.
        atol: Absolute floor for float comparisons (numpy semantics:
              |a-b| <= atol + rtol*|b|). Default 0.0 keeps same-run equivalence
              checks strict; committed-baseline comparisons pass a small floor so
              near-zero "dust" values are not compared by ratio.

    Returns:
        tuple: (passed, report_text) where passed is bool and report_text is str
    """
    report = StringIO()
    all_passed = True
    had_warnings = False

    # Check halo counts match
    if len(halos1) != len(halos2):
        report.write(f"\n❌ HALO COUNT MISMATCH:\n")
        report.write(f"  {label1}: {len(halos1)} halos\n")
        report.write(f"  {label2}: {len(halos2)} halos\n")
        return False, report.getvalue()

    n_halos = len(halos1)

    # Get all property names
    props1 = set(halos1.dtype.names)
    props2 = set(halos2.dtype.names)

    # Determine which properties to compare
    if properties_to_compare is not None:
        # Filter to requested properties that exist in both datasets
        common_props = sorted((props1 & props2) & properties_to_compare)

        # Report if some requested properties are missing
        missing_in_1 = properties_to_compare - props1
        missing_in_2 = properties_to_compare - props2

        report.write(f"\nComparing {n_halos} halos across {len(common_props)} core properties...\n")

        if missing_in_1:
            report.write(
                f"⚠️  Core properties missing in {label1}: {', '.join(sorted(missing_in_1))}\n"
            )
            all_passed = False
        if missing_in_2:
            report.write(
                f"⚠️  Core properties missing in {label2}: {', '.join(sorted(missing_in_2))}\n"
            )
            all_passed = False

        # Report non-core properties (informational only)
        extra_in_1 = props1 - properties_to_compare
        extra_in_2 = props2 - properties_to_compare
        if extra_in_1 or extra_in_2:
            report.write(f"ℹ️  Additional properties present but not compared:\n")
            if extra_in_1:
                report.write(f"  In {label1}: {', '.join(sorted(extra_in_1))}\n")
            if extra_in_2:
                report.write(f"  In {label2}: {', '.join(sorted(extra_in_2))}\n")
    else:
        # Compare all common properties
        common_props = sorted(props1 & props2)
        report.write(f"\nComparing {n_halos} halos across all {len(common_props)} properties...\n")

        if props1 != props2:
            report.write(f"\n⚠️  Property sets differ:\n")
            only_in_1 = props1 - props2
            only_in_2 = props2 - props1
            if only_in_1:
                report.write(f"  Only in {label1}: {', '.join(sorted(only_in_1))}\n")
            if only_in_2:
                report.write(f"  Only in {label2}: {', '.join(sorted(only_in_2))}\n")

    for prop_name in common_props:
        arr1 = halos1[prop_name]
        arr2 = halos2[prop_name]

        # Determine property type
        dtype = arr1.dtype

        # A property shaped differently on the two sides is not compared element by element
        if arr1.shape != arr2.shape:
            all_passed = False
            report.write(
                f"\n❌ Property '{prop_name}' shape mismatch: {label1} has shape {arr1.shape}, "
                f"{label2} has shape {arr2.shape}; not compared\n"
            )
            continue

        # Handle array properties (a second dimension of any width), element by element
        if arr1.ndim > 1 and np.issubdtype(dtype, np.floating):
            fail, warn = _float_bands(arr1, arr2, rtol, warn_rtol, atol)
            n_elements = arr1.size
            describe = lambda c, i, v1, v2, rel: (
                f"Halo {i} [{c}]: {label1}={v1:.6e}, {label2}={v2:.6e} (rel_diff={rel:.2e})"
            )
            if fail.size:
                all_passed = False
                summary = (
                    f"  Summary: {fail.size} element mismatches across "
                    f"{n_elements} total elements "
                    f"({100.0 * fail.size / n_elements:.2f}%)"
                )
                _write_float_band(report, prop_name, fail, describe, summary)
            if warn.size:
                had_warnings = True
                summary = (
                    f"  {YELLOW}Summary: {warn.size} elements within relaxed "
                    f"rtol={rtol:.1e} but exceed strict rtol={warn_rtol:.1e}{NC}"
                )
                _write_float_band(
                    report,
                    prop_name,
                    warn,
                    describe,
                    summary,
                    marker="⚠️",
                    kind="relaxed-tolerance warnings",
                    color=YELLOW,
                )

        elif arr1.ndim > 1 and np.issubdtype(dtype, np.integer):
            differing = np.nonzero(arr1 != arr2)
            if len(differing[0]):
                all_passed = False
                n_elements = arr1.size
                summary = (
                    f"  Summary: {len(differing[0])} element mismatches across "
                    f"{n_elements} total elements "
                    f"({100.0 * len(differing[0]) / n_elements:.2f}%)"
                )
                describe = lambda pos, v1, v2: (
                    f"Halo {pos[0]} [{pos[1]}]: {label1}={v1}, {label2}={v2}"
                )
                _write_int_diffs(report, prop_name, arr1, arr2, differing, describe, summary)

        # Handle scalar integer properties
        elif np.issubdtype(dtype, np.integer):
            # Exact comparison for integers
            differing = np.nonzero(arr1 != arr2)
            if len(differing[0]):
                all_passed = False
                summary = (
                    f"  Summary: {len(differing[0])} of {n_halos} halos differ "
                    f"({100.0 * len(differing[0]) / n_halos:.2f}%)"
                )
                describe = lambda pos, v1, v2: f"Halo {pos[0]}: {label1}={v1}, {label2}={v2}"
                _write_int_diffs(report, prop_name, arr1, arr2, differing, describe, summary)

        # Handle scalar floating-point properties
        elif np.issubdtype(dtype, np.floating):
            fail, warn = _float_bands(arr1, arr2, rtol, warn_rtol, atol)
            describe = lambda c, i, v1, v2, rel: (
                f"Halo {i}: {label1}={v1:.6e}, {label2}={v2:.6e} (rel_diff={rel:.2e})"
            )
            if fail.size:
                all_passed = False
                summary = (
                    f"  Summary: {fail.size} of {n_halos} halos differ "
                    f"({100.0 * fail.size / n_halos:.2f}%)"
                )
                _write_float_band(report, prop_name, fail, describe, summary)
            if warn.size:
                had_warnings = True
                summary = (
                    f"  {YELLOW}Summary: {warn.size} of {n_halos} halos within "
                    f"relaxed rtol={rtol:.1e} but exceed strict rtol={warn_rtol:.1e}{NC}"
                )
                _write_float_band(
                    report,
                    prop_name,
                    warn,
                    describe,
                    summary,
                    marker="⚠️",
                    kind="relaxed-tolerance warnings",
                    color=YELLOW,
                )

        else:
            # Unknown type - try exact comparison
            if not np.array_equal(arr1, arr2):
                report.write(
                    f"\n⚠️  Property '{prop_name}' (type {dtype}) differs but comparison method unknown\n"
                )
                all_passed = False

    if all_passed:
        report.write(
            f"\n{GREEN}✓ All {len(common_props)} properties match for all {n_halos} halos{NC}\n"
        )
        if had_warnings:
            report.write(
                f"{YELLOW}⚠ Passed at the relaxed tolerance, but some fields exceed the "
                f"strict baseline tolerance (warnings above).{NC}\n"
            )

    return all_passed, report.getvalue()
