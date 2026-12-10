#!/usr/bin/env python3
"""
Array fields in the test framework's comparators and checks: how compare_halos_comprehensive
(tests/framework/comparison.py), validate_range and find_nonfinite
(tests/framework/data_loader.py) and record_dtype_of (tests/framework/plot_checks.py) judge a
field with a second dimension, such as a vector (width 3) or a per-snapshot property of width N
(the simulation's snapshot count), beside a scalar field.

"Width" is a field's second dimension. Every width is judged the same way, element by element,
each element by its dtype: a float at the tolerances, an integer exactly. Width 3 is run beside
width 64 in each rule, so that no case can pass by a rule that holds for one width only. Each rule
has a known-good and a known-bad case.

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
_BAND = re.compile(
    r"Property '\w+' (mismatches|relaxed-tolerance warnings) \(showing worst \d+ of (\d+)"
)

ROWS = 4
WIDTH = 64
#: A scalar field, a vector and a per-snapshot property
WIDTHS = (None, 3, WIDTH)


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
    """A ROWS x width array of distinct positive values, all of order 1 to 300.

    A width of None gives the scalar field: ROWS values.
    """
    shape = (ROWS,) if width is None else (ROWS, width)
    return (1.0 + np.arange(np.prod(shape), dtype=np.float64).reshape(shape)).astype(dtype)


def _halo_lines(report):
    """The per-element and per-halo lines of a report."""
    return [line.strip() for line in _plain(report).splitlines() if line.strip().startswith("Halo")]


def _compare(test, base, dtype, **kwargs):
    """Compare one field, test against baseline: (passed, failures, warnings, report).

    The failure and warning counts are read from the report's headers, each the total of its band
    and not the ten shown.
    """
    passed, report = compare_halos_comprehensive(
        _record(Field=(dtype, test)), _record(Field=(dtype, base)), "test", "baseline", **kwargs
    )
    bands = {kind: int(count) for kind, count in _BAND.findall(_plain(report))}
    return passed, bands.get("mismatches", 0), bands.get("relaxed-tolerance warnings", 0), report


# --------------------------------------------------------------------------------------
# Rule 1: every element of a field is judged by its dtype, whatever the width
# --------------------------------------------------------------------------------------
TOLERANCES = dict(rtol=1e-3, warn_rtol=1e-6, atol=1e-12)

#: (case, change, tolerances, expected (passed, failures, warnings)); a change is a list of
#: (index, kind, amount) edits to the element at that row and column: "rel" scales it by
#: 1 + amount, "set" replaces it, "add" adds to it, "base" sets the baseline there to ``amount`` first
FLOAT_CASES = [
    ("equal", [], TOLERANCES, (True, 0, 0)),
    ("within the strict tolerance", [((2, 1), "rel", 1e-9)], TOLERANCES, (True, 0, 0)),
    ("between the tolerances warns", [((2, 1), "rel", 1e-4)], TOLERANCES, (True, 0, 1)),
    ("beyond the gate fails", [((2, 1), "rel", 0.5)], TOLERANCES, (False, 1, 0)),
    ("NaN fails", [((2, 1), "set", np.nan)], TOLERANCES, (False, 1, 0)),
    (
        "one of each band",
        [((0, 0), "rel", 0.5), ((2, 1), "rel", 1e-4), ((3, 2), "rel", 1e-9)],
        TOLERANCES,
        (False, 1, 1),
    ),
    (
        "dust against zero inside atol",
        [((2, 1), "base", 0), ((2, 1), "set", 1e-13)],
        TOLERANCES,
        (True, 0, 0),
    ),
    (
        "dust against zero beyond atol",
        [((2, 1), "base", 0), ((2, 1), "set", 1e-13)],
        dict(TOLERANCES, atol=0.0),
        (False, 1, 0),
    ),
]

#: Integer cases: the float tolerance never excuses a difference, however small the ratio
INT_CASES = [
    ("equal", [], TOLERANCES, (True, 0, 0)),
    ("off by one", [((2, 1), "add", 1)], TOLERANCES, (False, 1, 0)),
    (
        "off by one in a large value, a ratio inside the gate",
        [((2, 1), "base", 100000), ((2, 1), "add", 1)],
        TOLERANCES,
        (False, 1, 0),
    ),
    ("off by one against a huge tolerance", [((2, 1), "add", 1)], dict(rtol=1.0), (False, 1, 0)),
    ("two changed", [((0, 0), "add", -7), ((3, 2), "add", 2)], TOLERANCES, (False, 2, 0)),
]


def _edited(base, change):
    """A (test, baseline) pair: the baseline with ``change`` applied to a copy of it as the test."""
    base, test = base.copy(), base.copy()
    for index, kind, amount in change:
        index = index[:1] if base.ndim == 1 else index
        if kind == "base":
            base[index] = test[index] = amount
        elif kind == "rel":
            test[index] = base[index] * (1.0 + amount)
        elif kind == "add":
            test[index] = base[index] + amount
        else:
            test[index] = amount
    return test, base


def test_every_element_is_judged_by_its_dtype_at_every_width():
    """Float elements gate at the tolerances and integer elements exactly, at widths 3 and 64."""
    for width in WIDTHS:
        for dtype, cases in (
            (np.float64, FLOAT_CASES),
            (np.float32, FLOAT_CASES[:6]),
            (np.int32, INT_CASES),
        ):
            for case, change, tolerances, expected in cases:
                test, base = _edited(_history(width, dtype), change)
                passed, failures, warnings, report = _compare(test, base, dtype, **tolerances)
                name = f"width {width}, {np.dtype(dtype).name}, {case}"
                assert (passed, failures, warnings) == expected, f"{name}:\n{_plain(report)}"
                assert passed == ("✓ All" in _plain(report)), f"{name}:\n{_plain(report)}"


def test_changed_elements_are_named_by_row_and_column_worst_first():
    """A band lists its elements as Halo {row} [{column}], worst first, the worst ten of them."""
    for width in (3, WIDTH):
        float_test, float_base = _edited(
            _history(width), [((1, 2), "rel", 0.5), ((2, 1), "rel", 1.0)]
        )
        int_test, int_base = _edited(
            _history(width, np.int32), [((1, 2), "add", 2), ((2, 1), "add", 7)]
        )
        for dtype, test, base in (
            (np.float64, float_test, float_base),
            (np.int32, int_test, int_base),
        ):
            # Rank by the size of the difference, not by position: (2, 1) is the later element
            _passed, _failures, _warnings, report = _compare(test, base, dtype, rtol=1e-3)
            names = [line.split(":")[0] for line in _halo_lines(report)]
            assert names == ["Halo 2 [1]", "Halo 1 [2]"], f"width {width}, {dtype}: {names}"

        every = _history(width) * 2.0
        _passed, failures, _warnings, report = _compare(
            every, _history(width), np.float64, rtol=1e-3
        )
        text = _plain(report)
        assert failures == ROWS * width, text
        assert len(_halo_lines(report)) == 10, text
        assert f"... and {ROWS * width - 10} more" in text, text
        total = ROWS * width
        assert (
            f"Summary: {total} element mismatches across {total} total elements (100.00%)" in text
        )


def test_an_array_of_another_dtype_keeps_the_whole_field_report():
    """A boolean array of any width is compared whole, as a field of unknown type always was."""
    for width in (3, WIDTH):
        flags = np.zeros((ROWS, width), dtype=bool)
        changed = flags.copy()
        changed[2, 1] = True
        passed, report = compare_halos_comprehensive(
            _record(Flags=(np.bool_, changed)), _record(Flags=(np.bool_, flags)), "test", "baseline"
        )
        text = _plain(report)
        assert not passed, text
        assert "Property 'Flags' (type bool) differs but comparison method unknown" in text, text
        passed, report = compare_halos_comprehensive(
            _record(Flags=(np.bool_, flags)), _record(Flags=(np.bool_, flags.copy()))
        )
        assert passed, _plain(report)


# --------------------------------------------------------------------------------------
# Rule 2: a field shaped differently on the two sides fails, with no element compared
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
# Rule 3: validate_range checks every element of an array field
# --------------------------------------------------------------------------------------
def test_validate_range_counts_and_names_array_elements():
    """Out-of-range elements are counted and named by (row, column), at widths 3 and 64."""
    for width in (3, WIDTH):
        data = np.full((ROWS, width), 0.5)
        for row, column, value in (
            (3, 1, 9.0),
            (1, 2, 4.0),
            (0, 2, -1.0),
            (2, 0, 2.0),
            (2, 1, 2.0),
            (2, 2, 2.0),
            (0, 0, 3.0),
            (0, 1, 3.0),
        ):
            data[row, column] = value
        result = validate_range(_record(History=(np.float64, data)), "History", 0.0, 1.0)
        assert not result["passed"]
        assert result["count_above"] == 7 and result["count_below"] == 1, result
        assert result["min_value"] == -1.0 and result["max_value"] == 9.0, result
        assert result["examples_below"] == [((0, 2), -1.0)], result
        assert result["examples_above"] == [  # the first five, in row-major order
            ((0, 0), 3.0),
            ((0, 1), 3.0),
            ((1, 2), 4.0),
            ((2, 0), 2.0),
            ((2, 1), 2.0),
        ], result
        for (row, column), _value in result["examples_above"] + result["examples_below"]:
            assert type(row) is int and type(column) is int, result

        clean = np.full((ROWS, width), 0.5)
        result = validate_range(_record(History=(np.float64, clean)), "History", 0, 1)
        assert result["passed"] and result["examples_above"] == [] == result["examples_below"]


def test_validate_range_judges_a_vector_by_its_elements_and_a_scalar_by_its_row():
    """No element of [3, 4, 0] exceeds 4.5, whatever the vector's length; a scalar names its row."""
    pos = np.array([[3.0, 4.0, 0.0], [0.1, 0.1, 0.1], [0.0, 0.0, 0.0], [1.0, 2.0, 2.0]])
    result = validate_range(_record(Pos=(np.float64, pos)), "Pos", 0.0, 4.5)
    assert result["passed"] and result["max_value"] == 4.0, result

    scalar = validate_range(_record(Mvir=(np.float64, [0.5, 7.0, -2.0, 0.1])), "Mvir", 0.0, 1.0)
    assert scalar["examples_above"] == [(1, 7.0)], scalar
    assert scalar["examples_below"] == [(2, -2.0)], scalar
    assert type(scalar["examples_above"][0][0]) is int, scalar


# --------------------------------------------------------------------------------------
# Rule 4: the non-finite scan gives (row, column) examples for an array field
# --------------------------------------------------------------------------------------
def test_find_nonfinite_names_array_elements():
    """NaN and Inf elements are counted and named in row-major order, at widths 3 and 64."""
    for width in (3, WIDTH):
        data = _history(width)
        data[3, 2] = np.nan
        data[1, 0] = np.nan
        data[0, 1] = np.inf
        report = find_nonfinite(
            _record(History=(np.float64, data), Clean=(np.float64, _history(width))),
            max_examples=5,
        )
        nan = report["nan"]
        assert set(nan) == {"History"}, report
        assert nan["History"]["count"] == 2, report
        indices = [index for index, _value in nan["History"]["examples"]]
        assert indices == [(1, 0), (3, 2)], report
        assert all(math.isnan(value) for _index, value in nan["History"]["examples"]), report
        assert all(type(r) is int and type(c) is int for r, c in indices), report
        assert report["inf"] == {"History": {"count": 1, "examples": [((0, 1), math.inf)]}}, report

        many = _history(width)
        many[:, 2] = np.nan
        limited = find_nonfinite(_record(History=(np.float64, many)), max_examples=3)["nan"]
        assert limited["History"]["count"] == ROWS, limited
        assert [index for index, _v in limited["History"]["examples"]] == [(0, 2), (1, 2), (2, 2)]

        clean = find_nonfinite(_record(History=(np.float64, _history(width))))
        assert clean == {"nan": {}, "inf": {}}, clean


def test_find_nonfinite_names_a_scalar_by_its_int_row():
    """A scalar field's example index is its row."""
    mvir = np.ones(ROWS)
    mvir[3] = np.nan
    report = find_nonfinite(_record(Mvir=(np.float64, mvir)))
    [(row, value)] = report["nan"]["Mvir"]["examples"]
    assert row == 3 and type(row) is int and math.isnan(value), report
    assert report["nan"]["Mvir"]["count"] == 1, report


# --------------------------------------------------------------------------------------
# Rule 5: record_dtype_of types a per-snapshot property with one column per snapshot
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
                test_every_element_is_judged_by_its_dtype_at_every_width,
                test_changed_elements_are_named_by_row_and_column_worst_first,
                test_an_array_of_another_dtype_keeps_the_whole_field_report,
                test_a_shape_mismatch_fails_naming_both_shapes_in_either_order,
                test_validate_range_counts_and_names_array_elements,
                test_validate_range_judges_a_vector_by_its_elements_and_a_scalar_by_its_row,
                test_find_nonfinite_names_array_elements,
                test_find_nonfinite_names_a_scalar_by_its_int_row,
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
