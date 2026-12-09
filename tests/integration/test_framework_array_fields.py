#!/usr/bin/env python3
"""
Array fields in the test framework's comparators and checks: how compare_halos_comprehensive
(tests/framework/comparison.py), validate_range and find_nonfinite
(tests/framework/data_loader.py) and record_dtype_of (tests/framework/plot_checks.py) judge a
field with a second dimension, such as a per-snapshot property of width N (the simulation's
snapshot count), beside the scalar and three-component vector fields they already judged.

"Width" is a field's second dimension. A field of width 3 is a vector, by width alone; any other
width is an array, judged element by element. Each rule has a known-good and a known-bad case.
The scalar and vector report is pinned to a literal captured from the comparator as it was
before array fields were handled, on the input ``rule2_halos()`` builds.

Synthetic structured arrays only; needs no dataset, build or run.
Run with: python3 tests/integration/test_framework_array_fields.py
"""

import math
import re
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from framework import run_test_suite  # noqa: E402
from framework.comparison import compare_halos_comprehensive  # noqa: E402
from framework.data_loader import find_nonfinite, validate_range  # noqa: E402
from framework.plot_checks import (  # noqa: E402
    CORE_PROPERTIES,
    REPO_ROOT,
    record_dtype_of,
)

_ANSI = re.compile(r"\x1b\[[0-9;]*m")

ROWS = 4
WIDTH = 64


def _plain(text):
    """The report with its colour codes stripped."""
    return _ANSI.sub("", text)


def _record(**fields):
    """A structured array with one field per keyword: name=(dtype, values)."""
    first = next(iter(fields.values()))[1]
    rows = len(first)
    dtype = []
    for name, (base, values) in fields.items():
        shape = np.shape(values)[1:]
        dtype.append((name, base, shape) if shape else (name, base))
    record = np.zeros(rows, dtype=dtype)
    for name, (_base, values) in fields.items():
        record[name] = values
    return record


def _history(width=WIDTH, dtype=np.float64):
    """A ROWS x width array of distinct positive values, all of order 1 to 300."""
    return (1.0 + np.arange(ROWS * width, dtype=np.float64).reshape(ROWS, width)).astype(dtype)


def _halo_lines(report):
    """The per-element and per-halo lines of a report."""
    return [line.strip() for line in _plain(report).splitlines() if line.strip().startswith("Halo")]


# --------------------------------------------------------------------------------------
# Rule 1: a second dimension of any width but 3 is compared element by element
# --------------------------------------------------------------------------------------
def test_equal_width_64_float_and_integer_arrays_pass():
    """Two equal width-64 arrays, float and integer, pass with no element line."""
    halos = _record(
        History=(np.float64, _history()),
        Counts=(np.int32, _history(dtype=np.int32)),
    )
    passed, report = compare_halos_comprehensive(halos, halos.copy(), "test", "baseline", rtol=1e-6)
    assert passed, _plain(report)
    assert _halo_lines(report) == [], _plain(report)
    assert "✓ All 2 properties match for all 4 halos" in _plain(report), _plain(report)


def test_a_float_element_beyond_tolerance_fails_with_its_row_and_column():
    """Changed elements in columns past 3 fail, are listed worst-first and summarised."""
    base = _history()
    test = base.copy()
    test[2, 37] = 2.0 * base[2, 37]  # rel_diff 1.0
    test[1, 60] = 1.5 * base[1, 60]  # rel_diff 0.5, listed second although earlier in the array
    passed, report = compare_halos_comprehensive(
        _record(History=(np.float64, test)),
        _record(History=(np.float64, base)),
        "test",
        "baseline",
        rtol=1e-3,
    )
    text = _plain(report)
    assert not passed, text
    # base[2, 37] = 1 + 2*64 + 37 = 166; base[1, 60] = 1 + 64 + 60 = 125
    assert _halo_lines(report) == [
        "Halo 2 [37]: test=3.320000e+02, baseline=1.660000e+02 (rel_diff=1.00e+00)",
        "Halo 1 [60]: test=1.875000e+02, baseline=1.250000e+02 (rel_diff=5.00e-01)",
    ], text
    # 2 of 4 x 64 = 256 elements: 0.78125%
    assert "  Summary: 2 element mismatches across 256 total elements (0.78%)" in text, text
    assert "❌ Property 'History' mismatches (showing worst 2 of 2" in text, text


def test_an_array_float_element_inside_atol_passes_and_fails_without_it():
    """The absolute floor applies to array elements: 1e-13 against 0 passes only at atol=1e-12."""
    base = _history()
    base[2, 40] = 0.0
    test = base.copy()
    test[2, 40] = 1e-13
    halos1 = _record(History=(np.float64, test))
    halos2 = _record(History=(np.float64, base))
    passed, report = compare_halos_comprehensive(
        halos1, halos2, "test", "baseline", rtol=1e-3, atol=1e-12
    )
    assert passed, _plain(report)
    assert _halo_lines(report) == [], _plain(report)

    passed, report = compare_halos_comprehensive(
        halos1, halos2, "test", "baseline", rtol=1e-3, atol=0.0
    )
    text = _plain(report)
    assert not passed, text
    # Against a zero baseline rel_diff is |test| itself
    assert _halo_lines(report) == [
        "Halo 2 [40]: test=1.000000e-13, baseline=0.000000e+00 (rel_diff=1.00e-13)"
    ], text
    # 1 of 256 elements: 0.390625%
    assert "  Summary: 1 element mismatches across 256 total elements (0.39%)" in text, text


def test_a_float_element_within_rtol_but_beyond_warn_rtol_warns():
    """An element inside rtol but outside warn_rtol passes with a pooled warning."""
    base = _history()
    test = base.copy()
    test[3, 5] = base[3, 5] * (1.0 + 1e-4)
    passed, report = compare_halos_comprehensive(
        _record(History=(np.float64, test)),
        _record(History=(np.float64, base)),
        "test",
        "baseline",
        rtol=1e-3,
        warn_rtol=1e-6,
    )
    text = _plain(report)
    assert passed, text
    # base[3, 5] = 1 + 3*64 + 5 = 198
    assert _halo_lines(report) == [
        "Halo 3 [5]: test=1.980198e+02, baseline=1.980000e+02 (rel_diff=1.00e-04)"
    ], text
    assert (
        "  Summary: 1 elements within relaxed rtol=1.0e-03 but exceed strict rtol=1.0e-06" in text
    ), text
    assert "⚠️ Property 'History' relaxed-tolerance warnings" in text, text


def test_a_changed_integer_element_fails_exactly_ranked_by_gap():
    """Integer elements are compared exactly and ranked by the absolute integer gap."""
    base = _history(dtype=np.int32)
    test = base.copy()
    test[1, 10] = base[1, 10] + 2  # gap 2
    test[0, 50] = base[0, 50] - 7  # gap 7, listed first
    passed, report = compare_halos_comprehensive(
        _record(Counts=(np.int32, test)),
        _record(Counts=(np.int32, base)),
        "test",
        "baseline",
        rtol=1.0,  # a float tolerance never excuses an integer element
    )
    text = _plain(report)
    assert not passed, text
    # base[0, 50] = 51; base[1, 10] = 1 + 64 + 10 = 75
    assert _halo_lines(report) == [
        "Halo 0 [50]: test=44, baseline=51",
        "Halo 1 [10]: test=77, baseline=75",
    ], text
    assert "  Summary: 2 element mismatches across 256 total elements (0.78%)" in text, text


def test_an_array_of_another_dtype_keeps_the_whole_field_report():
    """A boolean array is compared whole, as a field of unknown type always was."""
    flags = np.zeros((ROWS, WIDTH), dtype=bool)
    changed = flags.copy()
    changed[2, 40] = True
    passed, report = compare_halos_comprehensive(
        _record(Flags=(np.bool_, changed)), _record(Flags=(np.bool_, flags)), "test", "baseline"
    )
    text = _plain(report)
    assert not passed, text
    assert "⚠️  Property 'Flags' (type bool) differs but comparison method unknown" in text, text
    passed, report = compare_halos_comprehensive(
        _record(Flags=(np.bool_, flags)), _record(Flags=(np.bool_, flags.copy()))
    )
    assert passed, _plain(report)


# --------------------------------------------------------------------------------------
# Rule 2: scalar and width-3 fields are reported exactly as before
# --------------------------------------------------------------------------------------
def rule2_halos():
    """The fixed (test, baseline) input whose report is pinned in RULE2_REPORT.

    Twelve rows of a scalar float, a scalar integer, a width-3 float and a width-3 integer field,
    each with differences beyond rtol=1e-3 and some within it but beyond warn_rtol=1e-6, and
    near-zero values inside atol=1e-12.
    """
    rows = 12
    mvir = np.linspace(1.0, 12.0, rows).astype(np.float32)
    mvir_test = mvir.copy()
    mvir_test[:11] *= 1.0 + 0.01 * np.arange(1, 12, dtype=np.float32)  # 11 failures
    mvir_test[11] *= np.float32(1.0 + 1e-4)  # a warning

    cold = np.linspace(0.5, 6.0, rows)
    cold[3] = cold[7] = 0.0
    cold_test = cold.copy()
    cold_test[3] = 1e-13  # inside atol
    cold_test[5] *= 1.0 + 1e-5  # a warning
    cold_test[7] = 1.0  # a failure against zero

    length = np.arange(20, 20 + rows, dtype=np.int32)
    length_test = length.copy()
    length_test[2] += 1
    length_test[9] -= 40

    pos = np.arange(1.0, 1.0 + 3 * rows, dtype=np.float32).reshape(rows, 3)
    pos[8, 0] = 0.0
    pos_test = pos.copy()
    pos_test[4, 1] *= 1.5  # a failure
    pos_test[6, 2] *= np.float32(1.0 + 2e-5)  # a warning
    pos_test[8, 0] = 1e-13  # inside atol

    spin = (np.arange(3 * rows, dtype=np.int32) + 10).reshape(rows, 3)
    spin[10, 0] = 100000
    spin_test = spin.copy()
    spin_test[1, 2] += 1  # a failure: 15 against 16
    spin_test[10, 0] += 1  # a warning: rel_diff 1e-5

    def build(m, c, n, p, s):
        return _record(
            Mvir=(np.float32, m),
            ColdGas=(np.float64, c),
            Len=(np.int32, n),
            Pos=(np.float32, p),
            Spin=(np.int32, s),
        )

    return (
        build(mvir_test, cold_test, length_test, pos_test, spin_test),
        build(mvir, cold, length, pos, spin),
    )


#: compare_halos_comprehensive(*rule2_halos(), "test", "baseline", rtol=1e-3, warn_rtol=1e-6,
#: atol=1e-12) as reported before array fields were handled, colour codes stripped.
RULE2_REPORT = (
    "\n"
    "Comparing 12 halos across all 5 properties...\n"
    "\n"
    "❌ Property 'ColdGas' mismatches (showing worst 1 of 1 by descending diff):\n"
    "  Halo 7: test=1.000000e+00, baseline=0.000000e+00 (rel_diff=1.00e+00)\n"
    "  Summary: 1 of 12 halos differ (8.33%)\n"
    "\n"
    "⚠️ Property 'ColdGas' relaxed-tolerance warnings (showing worst 1 of 1 by descending diff):\n"
    "  Halo 5: test=3.000030e+00, baseline=3.000000e+00 (rel_diff=1.00e-05)\n"
    "  Summary: 1 of 12 halos within relaxed rtol=1.0e-03 but exceed strict rtol=1.0e-06\n"
    "\n"
    "❌ Property 'Len' mismatches (showing worst 2 of 2 by descending diff):\n"
    "  Halo 9: test=-11, baseline=29\n"
    "  Halo 2: test=23, baseline=22\n"
    "  Summary: 2 of 12 halos differ (16.67%)\n"
    "\n"
    "❌ Property 'Mvir' mismatches (showing worst 10 of 11 by descending diff):\n"
    "  Halo 10: test=1.221000e+01, baseline=1.100000e+01 (rel_diff=1.10e-01)\n"
    "  Halo 9: test=1.100000e+01, baseline=1.000000e+01 (rel_diff=1.00e-01)\n"
    "  Halo 8: test=9.810000e+00, baseline=9.000000e+00 (rel_diff=9.00e-02)\n"
    "  Halo 7: test=8.640000e+00, baseline=8.000000e+00 (rel_diff=8.00e-02)\n"
    "  Halo 6: test=7.490000e+00, baseline=7.000000e+00 (rel_diff=7.00e-02)\n"
    "  Halo 5: test=6.360000e+00, baseline=6.000000e+00 (rel_diff=6.00e-02)\n"
    "  Halo 4: test=5.250000e+00, baseline=5.000000e+00 (rel_diff=5.00e-02)\n"
    "  Halo 3: test=4.160000e+00, baseline=4.000000e+00 (rel_diff=4.00e-02)\n"
    "  Halo 2: test=3.090000e+00, baseline=3.000000e+00 (rel_diff=3.00e-02)\n"
    "  Halo 1: test=2.040000e+00, baseline=2.000000e+00 (rel_diff=2.00e-02)\n"
    "  ... and 1 more\n"
    "  Summary: 11 of 12 halos differ (91.67%)\n"
    "\n"
    "⚠️ Property 'Mvir' relaxed-tolerance warnings (showing worst 1 of 1 by descending diff):\n"
    "  Halo 11: test=1.200120e+01, baseline=1.200000e+01 (rel_diff=1.00e-04)\n"
    "  Summary: 1 of 12 halos within relaxed rtol=1.0e-03 but exceed strict rtol=1.0e-06\n"
    "\n"
    "❌ Property 'Pos' mismatches (showing worst 1 of 1 by descending diff):\n"
    "  Halo 4 [y]: test=2.100000e+01, baseline=1.400000e+01 (rel_diff=5.00e-01)\n"
    "  Summary: 1 component mismatches across 36 total components (2.78%)\n"
    "\n"
    "⚠️ Property 'Pos' relaxed-tolerance warnings (showing worst 1 of 1 by descending diff):\n"
    "  Halo 6 [z]: test=2.100042e+01, baseline=2.100000e+01 (rel_diff=2.00e-05)\n"
    "  Summary: 1 components within relaxed rtol=1.0e-03 but exceed strict rtol=1.0e-06\n"
    "\n"
    "❌ Property 'Spin' mismatches (showing worst 1 of 1 by descending diff):\n"
    "  Halo 1 [z]: test=1.600000e+01, baseline=1.500000e+01 (rel_diff=6.67e-02)\n"
    "  Summary: 1 component mismatches across 36 total components (2.78%)\n"
    "\n"
    "⚠️ Property 'Spin' relaxed-tolerance warnings (showing worst 1 of 1 by descending diff):\n"
    "  Halo 10 [x]: test=1.000010e+05, baseline=1.000000e+05 (rel_diff=1.00e-05)\n"
    "  Summary: 1 components within relaxed rtol=1.0e-03 but exceed strict rtol=1.0e-06\n"
)


def test_scalar_and_vector_fields_report_exactly_as_before():
    """The scalar and width-3 report equals the literal captured before array fields."""
    test, baseline = rule2_halos()
    passed, report = compare_halos_comprehensive(
        test, baseline, "test", "baseline", rtol=1e-3, warn_rtol=1e-6, atol=1e-12
    )
    assert not passed
    assert _plain(report) == RULE2_REPORT, _plain(report)


# --------------------------------------------------------------------------------------
# Rule 3: a field shaped differently on the two sides fails, with no element compared
# --------------------------------------------------------------------------------------
def test_a_shape_mismatch_fails_naming_both_shapes_in_either_order():
    """Two widths, or a second dimension on one side only, fail and compare no element."""
    rng = np.random.default_rng(7)
    shapes = {
        "64 against 50": ((ROWS, 64), (ROWS, 50)),
        "3 against 4": ((ROWS, 3), (ROWS, 4)),
        "64 against a scalar": ((ROWS, 64), (ROWS,)),
        "3 against a scalar": ((ROWS, 3), (ROWS,)),
    }
    for case, (shape_a, shape_b) in shapes.items():
        for first, second in ((shape_a, shape_b), (shape_b, shape_a)):
            name = f"{case}, {first} first"
            same = np.arange(ROWS, dtype=np.float64)
            halos1 = _record(Mvir=(np.float64, same), Field=(np.float64, rng.uniform(1, 2, first)))
            halos2 = _record(Mvir=(np.float64, same), Field=(np.float64, rng.uniform(3, 4, second)))
            passed, report = compare_halos_comprehensive(halos1, halos2, "test", "baseline")
            text = _plain(report)
            assert not passed, f"{name}: passed\n{text}"
            assert (
                f"Property 'Field' shape mismatch: test has shape {first}, "
                f"baseline has shape {second}; not compared" in text
            ), f"{name}:\n{text}"
            assert _halo_lines(report) == [], f"{name}: an element was compared\n{text}"
            assert "✓ All" not in text, f"{name}:\n{text}"


# --------------------------------------------------------------------------------------
# Rule 4: validate_range checks every element of an array field
# --------------------------------------------------------------------------------------
def test_validate_range_counts_and_names_array_elements():
    """Out-of-range elements of a width-64 field are counted and named by (row, column)."""
    data = np.full((ROWS, WIDTH), 0.5)
    for row, column, value in ((3, 1, 9.0), (1, 60, 5.0), (1, 2, 4.0), (0, 63, -1.0)):
        data[row, column] = value
    for column in range(10, 14):
        data[2, column] = 2.0  # four more above: seven in all, five shown
    result = validate_range(_record(History=(np.float64, data)), "History", 0.0, 1.0)
    assert not result["passed"]
    assert result["count_above"] == 7 and result["count_below"] == 1, result
    assert result["min_value"] == -1.0 and result["max_value"] == 9.0, result
    assert result["examples_below"] == [((0, 63), -1.0)], result
    assert result["examples_above"] == [
        ((1, 2), 4.0),
        ((1, 60), 5.0),
        ((2, 10), 2.0),
        ((2, 11), 2.0),
        ((2, 12), 2.0),
    ], result
    for (row, column), _value in result["examples_above"] + result["examples_below"]:
        assert type(row) is int and type(column) is int, result

    clean = validate_range(
        _record(History=(np.float64, np.full((ROWS, WIDTH), 0.5))), "History", 0, 1
    )
    assert clean["passed"] and clean["examples_above"] == [] == clean["examples_below"], clean


def test_validate_range_keeps_the_vector_magnitude_and_the_scalar_row():
    """A width-3 field is judged by its magnitude and a scalar field names its int row."""
    pos = np.array([[3.0, 4.0, 0.0], [0.1, 0.1, 0.1], [0.0, 0.0, 0.0], [1.0, 2.0, 2.0]])
    vector = validate_range(_record(Pos=(np.float64, pos)), "Pos", 0.0, 4.5)
    assert vector["count_above"] == 1 and vector["count_below"] == 0, vector
    assert vector["examples_above"] == [(0, 5.0)], vector
    assert type(vector["examples_above"][0][0]) is int, vector
    assert vector["max_value"] == 5.0 and vector["min_value"] == 0.0, vector

    scalar = validate_range(_record(Mvir=(np.float64, [0.5, 7.0, -2.0, 0.1])), "Mvir", 0.0, 1.0)
    assert scalar["examples_above"] == [(1, 7.0)], scalar
    assert scalar["examples_below"] == [(2, -2.0)], scalar
    assert type(scalar["examples_above"][0][0]) is int, scalar


# --------------------------------------------------------------------------------------
# Rule 5: the non-finite scan gives (row, column) examples for an array field
# --------------------------------------------------------------------------------------
def test_find_nonfinite_names_array_elements():
    """NaN and Inf elements of a width-64 field are counted and named in row-major order."""
    data = _history()
    data[3, 2] = np.nan
    data[1, 50] = np.nan
    data[0, 7] = np.inf
    report = find_nonfinite(
        _record(History=(np.float64, data), Clean=(np.float64, _history())), max_examples=5
    )
    nan = report["nan"]
    assert set(nan) == {"History"}, report
    assert nan["History"]["count"] == 2, report
    indices = [index for index, _value in nan["History"]["examples"]]
    assert indices == [(1, 50), (3, 2)], report
    assert all(math.isnan(value) for _index, value in nan["History"]["examples"]), report
    assert all(type(r) is int and type(c) is int for r, c in indices), report
    assert report["inf"] == {"History": {"count": 1, "examples": [((0, 7), math.inf)]}}, report

    many = _history()
    many[:, 20] = np.nan
    limited = find_nonfinite(_record(History=(np.float64, many)), max_examples=3)["nan"]
    assert limited["History"]["count"] == ROWS, limited
    assert [index for index, _v in limited["History"]["examples"]] == [(0, 20), (1, 20), (2, 20)]

    clean = find_nonfinite(_record(History=(np.float64, _history())))
    assert clean == {"nan": {}, "inf": {}}, clean


def test_find_nonfinite_keeps_vector_and_scalar_examples():
    """A width-3 field gives its count and no examples; a scalar field names its int row."""
    pos = np.ones((ROWS, 3))
    pos[2, 1] = np.nan
    mvir = np.ones(ROWS)
    mvir[3] = np.nan
    report = find_nonfinite(_record(Pos=(np.float64, pos), Mvir=(np.float64, mvir)))
    assert report["nan"]["Pos"] == {"count": 1, "examples": []}, report
    [(row, value)] = report["nan"]["Mvir"]["examples"]
    assert row == 3 and type(row) is int and math.isnan(value), report
    assert report["nan"]["Mvir"]["count"] == 1, report


# --------------------------------------------------------------------------------------
# Rule 6: record_dtype_of types a per-snapshot property with one column per snapshot
# --------------------------------------------------------------------------------------
def _galaxy_properties(directory, entries):
    """Write a galaxy property file declaring (name, type) output properties; return its pair."""
    path = Path(directory) / "model_properties.yaml"
    lines = ["galaxy_properties:"]
    for name, ptype in entries:
        lines += [f"  - name: {name}", f"    type: {ptype}", "    output: true"]
    path.write_text("\n".join(lines) + "\n")
    return (path, "galaxy_properties")


def _simulation_files(name):
    """The core and one repository simulation's halo property files, as (file, key) pairs."""
    return (
        (CORE_PROPERTIES, "halo_properties"),
        (REPO_ROOT / "simulations" / name / "halo_properties.yaml", "halo_properties"),
    )


PER_SNAPSHOT = [("SfrHistory", "float_per_snapshot"), ("MassHistory", "double_per_snapshot")]


def test_an_explicit_count_types_each_per_snapshot_property():
    """An explicit count gives each per-snapshot type its base type and that width."""
    with tempfile.TemporaryDirectory() as tmp:
        files = [_galaxy_properties(tmp, PER_SNAPSHOT + [("Mvir", "float")])]
        for count in (64, 50):
            dtype = record_dtype_of(files, snapshot_count=count)
            assert dtype["SfrHistory"] == np.dtype((np.float32, (count,))), dtype
            assert dtype["MassHistory"] == np.dtype((np.float64, (count,))), dtype
            assert dtype["Mvir"] == np.dtype(np.float32), dtype


def test_the_count_is_read_from_the_one_simulation_given():
    """Without a count, the width is the snapshot count of the simulation among the files."""
    with tempfile.TemporaryDirectory() as tmp:
        galaxy = _galaxy_properties(tmp, PER_SNAPSHOT)
        for simulation, count in (("mini-millennium", 64), ("micro-uchuu", 50)):
            dtype = record_dtype_of([*_simulation_files(simulation), galaxy])
            assert dtype["SfrHistory"] == np.dtype((np.float32, (count,))), (simulation, dtype)
            assert dtype["MassHistory"] == np.dtype((np.float64, (count,))), (simulation, dtype)


def test_an_existing_call_needs_no_snapshot_helper():
    """Files with no per-snapshot property are typed without importing the snapshot helper."""
    sys.modules.pop("snapshot_arrays", None)
    with tempfile.TemporaryDirectory() as tmp:
        files = [
            *_simulation_files("mini-millennium"),
            _galaxy_properties(tmp, [("Pos", "vec3_float"), ("Len", "int")]),
        ]
        dtype = record_dtype_of(files)
        assert dtype["Pos"] == np.dtype((np.float32, (3,))) and dtype["Len"] == np.int32, dtype
        # A per-snapshot property with its count given needs no simulation and no helper
        record_dtype_of([_galaxy_properties(tmp, PER_SNAPSHOT)], snapshot_count=7)
    assert "snapshot_arrays" not in sys.modules


def test_an_unresolvable_count_raises_naming_the_property():
    """No simulation, two simulations, or a simulation with no snapshot list each refuse.

    Each message names the property and its own reason, so a refusal for the wrong reason (a
    lone halo_properties.yaml taken for a simulation, say) does not pass.
    """
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        galaxy = _galaxy_properties(tmp, [("SfrHistory", "float_per_snapshot")])
        lone = tmp / "lone"
        lone.mkdir()
        (lone / "halo_properties.yaml").write_text("halo_properties: []\n")
        listless = tmp / "listless"
        listless.mkdir()
        (listless / "halo_properties.yaml").write_text("halo_properties: []\n")
        (listless / "simulation_info.yaml").write_text("input:\n  tree_type: lhalo_binary\n")
        cases = {
            "no simulation_info.yaml beside the file": (
                [
                    (CORE_PROPERTIES, "halo_properties"),
                    (lone / "halo_properties.yaml", "halo_properties"),
                    galaxy,
                ],
                "found 0: none",
            ),
            "two simulations": (
                [
                    *_simulation_files("mini-millennium"),
                    *_simulation_files("micro-uchuu")[1:],
                    galaxy,
                ],
                "found 2: ",
            ),
            "no snapshot list": (
                [(listless / "halo_properties.yaml", "halo_properties"), galaxy],
                "no input.snapshot_list_file",
            ),
        }
        for case, (files, reason) in cases.items():
            try:
                record_dtype_of(files)
            except ValueError as exc:
                assert "'SfrHistory'" in str(exc), f"{case}: {exc}"
                assert reason in str(exc), f"{case}: {exc}"
            else:
                raise AssertionError(f"{case}: no ValueError")


def test_an_unknown_type_raises_key_error_naming_it():
    """A type string the table does not know raises KeyError naming it.

    Also when a per-snapshot property declared before it has no count and no simulation to
    count from: the unknown type is reported, not the unresolvable count.
    """
    cases = {
        "unknown type alone": [("Odd", "int_per_snapshot")],
        "after an unresolvable per-snapshot property": [
            ("SfrHistory", "float_per_snapshot"),
            ("Odd", "int_per_snapshot"),
        ],
    }
    with tempfile.TemporaryDirectory() as tmp:
        for case, entries in cases.items():
            files = [_galaxy_properties(tmp, entries)]
            for count in (None, 64):
                try:
                    record_dtype_of(files, snapshot_count=count)
                except KeyError as exc:
                    assert exc.args == ("int_per_snapshot",), f"{case}, count {count}: {exc!r}"
                except ValueError as exc:
                    raise AssertionError(f"{case}, count {count}: ValueError {exc}") from exc
                else:
                    raise AssertionError(f"{case}, count {count}: no KeyError")


if __name__ == "__main__":
    sys.exit(
        run_test_suite(
            [
                test_equal_width_64_float_and_integer_arrays_pass,
                test_a_float_element_beyond_tolerance_fails_with_its_row_and_column,
                test_an_array_float_element_inside_atol_passes_and_fails_without_it,
                test_a_float_element_within_rtol_but_beyond_warn_rtol_warns,
                test_a_changed_integer_element_fails_exactly_ranked_by_gap,
                test_an_array_of_another_dtype_keeps_the_whole_field_report,
                test_scalar_and_vector_fields_report_exactly_as_before,
                test_a_shape_mismatch_fails_naming_both_shapes_in_either_order,
                test_validate_range_counts_and_names_array_elements,
                test_validate_range_keeps_the_vector_magnitude_and_the_scalar_row,
                test_find_nonfinite_names_array_elements,
                test_find_nonfinite_keeps_vector_and_scalar_examples,
                test_an_explicit_count_types_each_per_snapshot_property,
                test_the_count_is_read_from_the_one_simulation_given,
                test_an_existing_call_needs_no_snapshot_helper,
                test_an_unresolvable_count_raises_naming_the_property,
                test_an_unknown_type_raises_key_error_naming_it,
            ],
            "Array fields in the framework's comparators and checks "
            "(test_framework_array_fields.py)",
        )
    )
