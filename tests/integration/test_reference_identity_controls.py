#!/usr/bin/env python3
"""
Known-good and known-bad controls for the reference-identity gate's verdict functions.

The reference-identity gate (``tests/manual/test_reference_identity.py``) turns two runs of real
data into a verdict through functions whose output its receipts rest on. Each is exercised here on
inputs built by the test, with the expected outcome of every case stated from how the case is
built, never read back from the function: a known-good case must report nothing, a known-bad case
must report exactly the errors its construction puts in (one per difference built in).

Functions controlled, each case naming its function in its docstring:

- ``compare_outputs``, ``compare_hdf5_file`` and ``compare_attributes``
  (``tests/framework/parity_gate.py``), on two synthetic runs (``build_run``);
- ``check_provenance`` (a method of the gate's ``ReferenceIdentity``);
- ``run_manual_gate`` (``tests/framework/parity_gate.py``);
- ``committed_run_file`` and ``redirect_output`` (the gate), on a throwaway git repository;
- ``resolve_reference`` (``tests/framework/parity_gate.py``), on a throwaway git repository.

The per-ID galaxy bytes under ``strict_galaxies=True`` and the ``output_schema.json``
``source_md5`` rule are controlled by ``test_parity_gate_helpers.py`` and are not repeated.
Every ``parity_gate`` function is called through the module (``parity_gate.compare_outputs``), so
a temporary stub patched into that namespace reaches the functions that call each other.

Needs no dataset or build. The throwaway repositories are created under ``TMPDIR``, which must lie
outside this repository. Run with: python3 tests/integration/test_reference_identity_controls.py
"""

import contextlib
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
from functools import partial
from pathlib import Path
from unittest import mock

import h5py
import numpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from framework import parity_gate  # noqa: E402
from framework import TestNotApplicable, TestSkipped, run_test_suite  # noqa: E402

GATE_PATH = Path(__file__).resolve().parents[1] / "manual" / "test_reference_identity.py"


def _load_gate():
    """The gate's module, loaded from its path under a name of this file's own.

    It is registered in ``sys.modules`` before it runs, as an import would, because its
    dataclasses look their module up there.
    """
    spec = importlib.util.spec_from_file_location("reference_identity_controls_gate", GATE_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


GATE = _load_gate()

#: Git isolated from the user's and the system's configuration, with a fixed identity.
GIT_ENV = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "Identity Controls Test",
    "GIT_AUTHOR_EMAIL": "identity-controls-test@example.invalid",
    "GIT_COMMITTER_NAME": "Identity Controls Test",
    "GIT_COMMITTER_EMAIL": "identity-controls-test@example.invalid",
}

# --------------------------------------------------------------------------
# The synthetic run
# --------------------------------------------------------------------------

GALAXY_DTYPE = numpy.dtype([("UniqueGalaxyID", "<i8"), ("Mvir", "<f4")])

#: Three galaxies of one snapshot; the last is a created row (UniqueGalaxyID < 0).
GALAXY_ROWS = [(1, 1.0), (2, 2.0), (-1, 3.0)]

#: The ``RunProperties`` datasets (bytes) and their value in one byte different.
PARAMETERS, PARAMETERS_ALTERED = b"alpha=1\n", b"alpha=2\n"
FIELD_METADATA, FIELD_METADATA_ALTERED = b"Mvir 1e10\n", b"Mvir 1e11\n"
ENABLED_MODULES, ENABLED_MODULES_ALTERED = b"cooling\n", b"coolinh\n"

#: The non-Galaxies dataset of the snapshot group, its value in one byte different, as another
#: dtype and as another shape.
EXTRA = numpy.array([1, 2, 3], dtype="<i4")
EXTRA_ALTERED = numpy.array([1, 2, 4], dtype="<i4")
EXTRA_WIDER = numpy.array([1, 2, 3], dtype="<i8")
EXTRA_LONGER = numpy.array([1, 2, 3, 4], dtype="<i4")

#: ``metadata/`` files and the one other file: ``version_info.json`` is judged by name.
VERSION_INFO = '{"git_commit": "aaaa"}'
VERSION_INFO_ALTERED = '{"git_commit": "bbbb"}'


#: The synthetic path-valued ``RunProperties`` attributes. The Mimic writer stores its string
#: parameters, such as ``SimulationDir``, as fixed-width strings of ``MAX_STRING_LEN`` bytes
#: (``src/io/output/metadata_hdf5.c``); it writes no ``OutputDir``, which is a second synthetic path
#: attribute here. No Mimic output writer uses a variable-length string, and the gate's path-prefix
#: rule does not reach one: ``attribute_signature`` labels it ``|O:utf-8`` with a UTF-32 payload
#: from ``numpy.asarray(str)``, and ``attribute_text`` returns no text for that label.
PATH_ATTRIBUTES = ("SimulationDir", "OutputDir")
PATH_ATTRIBUTE_DTYPE = "S1024"

#: The two runs' directory names, of different length so that the prefixes differ in length.
BASE_NAME, OTHER_NAME = "wt-a", "worktree-b"


def _text(value) -> bytes:
    return value.encode() if isinstance(value, str) else value


def build_run(
    directory: Path,
    *,
    rows=GALAXY_ROWS,
    embed_prefix: bool = False,
    run_attrs: dict | None = None,
    version_attrs: dict | None = None,
    datasets: dict | None = None,
    extra=EXTRA,
    master_edit=None,
    partition_edit=None,
    files: dict | None = None,
) -> parity_gate.OutputRun:
    """A one-snapshot run: a master file linking one partition file's Galaxies.

    The master holds ``RunProperties`` (attributes, the ``Parameters``, ``FieldMetadata`` and
    ``EnabledModules`` datasets, a ``Version`` group with its attributes); the partition holds the
    snapshot group ``Snap000`` with ``Galaxies`` and a non-Galaxies dataset ``Extra``. The
    path-valued attributes (``SimulationDir``, ``OutputDir``) are fixed-width byte strings of one
    width (``PATH_ATTRIBUTE_DTYPE``, whatever their content), as the Mimic writer stores its string
    parameters; every other string attribute is an ordinary Python ``str``. By default no text
    embeds the run's own path, so two runs built alike are identical; ``embed_prefix`` makes the
    path-valued attributes and ``metadata/run.yaml`` embed ``directory``.

    ``run_attrs`` and ``version_attrs`` set or (value None) remove attributes, ``datasets`` replaces
    ``RunProperties`` datasets (bytes), ``master_edit(handle)`` and ``partition_edit(handle)`` edit
    the open files last, and ``files`` sets or (value None) removes files below the run directory.
    ``rows`` empty gives a run with no galaxy rows.
    """
    directory.mkdir(parents=True)
    base = f"{directory}/" if embed_prefix else "/data/"
    attrs = {
        "ModelName": "test",
        "SimulationName": "sim",
        "TimestepScheme": "fixed",
        "Seed": numpy.int64(7),
        "SimulationDir": f"{base}trees",
        "OutputDir": f"{base}out",
        "RunEndTime": "2026-01-01T00:00:00",
        **(run_attrs or {}),
    }
    version = {
        "version": "1.0",
        "git_commit": "aaaa",
        "git_branch": "main",
        "git_date": "2026-01-01",
        "build_date": "2026-01-02",
        **(version_attrs or {}),
    }
    named = {
        "Parameters": PARAMETERS,
        "FieldMetadata": FIELD_METADATA,
        "EnabledModules": ENABLED_MODULES,
        **(datasets or {}),
    }
    with h5py.File(directory / "model.hdf5", "w") as master:
        group = master.create_group("RunProperties")
        for name, value in attrs.items():
            if value is not None:
                if name in PATH_ATTRIBUTES and isinstance(value, str):
                    value = numpy.array(value.encode(), dtype=PATH_ATTRIBUTE_DTYPE)
                group.attrs[name] = value
        for name, value in named.items():
            group[name] = numpy.frombuffer(value, dtype=numpy.uint8)
        group.create_group("Version")
        for name, value in version.items():
            if value is not None:
                group["Version"].attrs[name] = value
        master["Snap000/File0/Galaxies"] = h5py.ExternalLink("model_0.hdf5", "Snap000/Galaxies")
        if master_edit is not None:
            master_edit(master)
    with h5py.File(directory / "model_0.hdf5", "w") as part:
        part["Snap000/Galaxies"] = numpy.array(rows, dtype=GALAXY_DTYPE)
        part["Snap000/Extra"] = extra
        if partition_edit is not None:
            partition_edit(part)
    contents = {
        "metadata/output_schema.json": '{"fields": []}',
        "metadata/version_info.json": VERSION_INFO,
        "metadata/run.yaml": f"output_directory: {base}out\n",
        **(files or {}),
    }
    for name, value in contents.items():
        if value is not None:
            (directory / name).parent.mkdir(exist_ok=True)
            (directory / name).write_bytes(_text(value))
    return parity_gate.OutputRun(directory, (str(directory),))


def _runs(tmp: str, base_kwargs: dict | None = None, other_kwargs: dict | None = None):
    """Two runs under ``tmp``, ``base`` and ``other``, built with the keyword arguments given."""
    root = Path(tmp)
    return (
        build_run(root / BASE_NAME, **(base_kwargs or {})),
        build_run(root / OTHER_NAME, **(other_kwargs or {})),
    )


def _outputs(base, other):
    """``compare_outputs``' report; its comparator output (if any) is kept off the console."""
    with contextlib.redirect_stdout(io.StringIO()):
        return parity_gate.compare_outputs(base, other)


def _file(base, other, rel: str = "model.hdf5"):
    """``compare_hdf5_file``'s report on one file of the two runs."""
    report = parity_gate.Report()
    parity_gate.compare_hdf5_file(rel, base, other, report)
    return report


def _attributes(base, other, path: str = "RunProperties"):
    """``compare_attributes``' report on one group of the two runs' master files."""
    report = parity_gate.Report()
    with h5py.File(base.directory / "model.hdf5") as a, h5py.File(
        other.directory / "model.hdf5"
    ) as b:
        parity_gate.compare_attributes("model.hdf5", path, a[path], b[path], base, other, report)
    return report


# --------------------------------------------------------------------------
# compare_outputs
# --------------------------------------------------------------------------


def test_compare_outputs_accepts_identical_runs():
    """compare_outputs, known-good: two runs built alike give no error, no permitted difference,
    the five files both hold and the three galaxy rows (tree and created) compared."""
    with tempfile.TemporaryDirectory() as tmp:
        report = _outputs(*_runs(tmp))
        assert report.errors == [], report.errors
        assert report.permitted == [], report.permitted
        assert (report.files, report.galaxies) == (5, 3), report.summary()


def test_compare_outputs_permits_the_named_provenance_differences():
    """compare_outputs, known-good: runs differing only in ``RunProperties/Version@git_commit``,
    ``RunEndTime`` and the content of ``metadata/version_info.json`` give those three permitted
    differences and no error."""
    with tempfile.TemporaryDirectory() as tmp:
        base, other = _runs(
            tmp,
            other_kwargs={
                "version_attrs": {"git_commit": "bbbb"},
                "run_attrs": {"RunEndTime": "2026-02-02T00:00:00"},
                "files": {"metadata/version_info.json": VERSION_INFO_ALTERED},
            },
        )
        report = _outputs(base, other)
        assert report.errors == [], report.errors
        assert sorted(report.permitted) == [
            "RunProperties/Version@git_commit",
            "RunProperties@RunEndTime",
            "metadata/version_info.json",
        ], report.permitted


def test_compare_outputs_accepts_two_worktrees_differing_only_in_path_prefix():
    """compare_outputs, known-good: both runs embed their own directory in the path-valued
    ``RunProperties`` attributes and in ``metadata/run.yaml``; they differ in that prefix only."""
    with tempfile.TemporaryDirectory() as tmp:
        base, other = _runs(tmp, {"embed_prefix": True}, {"embed_prefix": True})
        report = _outputs(base, other)
        assert report.errors == [], report.errors
        assert sorted(report.permitted) == [
            "metadata/run.yaml: path prefix only",
            "path-valued attribute RunProperties@OutputDir (path prefix only)",
            "path-valued attribute RunProperties@SimulationDir (path prefix only)",
        ], report.permitted


def test_compare_outputs_rejects_metadata_text_differing_beyond_the_path_prefix():
    """compare_outputs, known-bad: as the path-prefix case, but ``metadata/run.yaml`` of the
    candidate also has one further character (``x`` after the prefix)."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        base = build_run(root / BASE_NAME, embed_prefix=True)
        other = build_run(
            root / OTHER_NAME,
            embed_prefix=True,
            files={"metadata/run.yaml": f"output_directory: {root / OTHER_NAME}/outx\n"},
        )
        report = _outputs(base, other)
        assert report.errors == ["metadata/run.yaml: content differs beyond the path prefix"]


def test_compare_outputs_rejects_another_metadata_file_that_differs():
    """compare_outputs, known-bad: ``metadata/run.yaml`` (neither ``output_schema.json`` nor
    ``version_info.json``) holds different text that embeds no run path."""
    with tempfile.TemporaryDirectory() as tmp:
        base, other = _runs(tmp, other_kwargs={"files": {"metadata/run.yaml": "other: text\n"}})
        report = _outputs(base, other)
        assert report.errors == ["metadata/run.yaml: content differs beyond the path prefix"]
        assert report.permitted == [], report.permitted


def test_compare_outputs_permits_a_version_info_that_differs():
    """compare_outputs, known-good: only ``metadata/version_info.json`` differs in content (both
    JSON objects); judged by name, the difference is permitted and no error."""
    with tempfile.TemporaryDirectory() as tmp:
        base, other = _runs(
            tmp, other_kwargs={"files": {"metadata/version_info.json": VERSION_INFO_ALTERED}}
        )
        report = _outputs(base, other)
        assert report.errors == [], report.errors
        assert report.permitted == ["metadata/version_info.json"], report.permitted


def test_compare_outputs_rejects_a_version_info_that_is_not_an_object():
    """compare_outputs, known-bad: the candidate's ``metadata/version_info.json`` holds a JSON
    array, which is one error naming the file and the side."""
    with tempfile.TemporaryDirectory() as tmp:
        base, other = _runs(tmp, other_kwargs={"files": {"metadata/version_info.json": "[1, 2]"}})
        report = _outputs(base, other)
        assert report.errors == ["metadata/version_info.json: candidate is not a JSON object"]


def test_compare_outputs_rejects_a_non_hdf5_file_on_one_side_only():
    """compare_outputs, known-bad: the candidate holds ``extra.log``, the baseline does not."""
    with tempfile.TemporaryDirectory() as tmp:
        base, other = _runs(tmp, other_kwargs={"files": {"extra.log": "text\n"}})
        report = _outputs(base, other)
        assert report.errors == [
            "file sets differ (only baseline [], only candidate ['extra.log'])"
        ], report.errors


def test_compare_outputs_rejects_a_non_hdf5_non_metadata_file_that_differs():
    """compare_outputs, known-bad: both runs hold ``notes.txt`` with different content."""
    with tempfile.TemporaryDirectory() as tmp:
        base, other = _runs(
            tmp, {"files": {"notes.txt": "one\n"}}, {"files": {"notes.txt": "two\n"}}
        )
        report = _outputs(base, other)
        assert report.errors == ["notes.txt: content differs"], report.errors


def test_compare_outputs_reports_two_runs_with_no_galaxy_rows():
    """compare_outputs, known-bad: two runs alike in everything but holding no galaxy rows give
    exactly ``["no galaxies compared"]``."""
    with tempfile.TemporaryDirectory() as tmp:
        report = _outputs(*_runs(tmp, {"rows": []}, {"rows": []}))
        assert report.errors == ["no galaxies compared"], report.errors


# --------------------------------------------------------------------------
# compare_attributes
# --------------------------------------------------------------------------


def test_compare_attributes_permits_the_attributes_the_rule_names():
    """compare_attributes, known-good: ``RunProperties/Version@git_commit`` and
    ``RunProperties@RunEndTime`` differ in value (same dtype and shape): permitted, no error."""
    with tempfile.TemporaryDirectory() as tmp:
        base, other = _runs(
            tmp,
            other_kwargs={
                "version_attrs": {"git_commit": "bbbb"},
                "run_attrs": {"RunEndTime": "2026-02-02T00:00:00"},
            },
        )
        version = _attributes(base, other, "RunProperties/Version")
        properties = _attributes(base, other, "RunProperties")
        assert version.errors == properties.errors == [], (version.errors, properties.errors)
        assert version.permitted == ["RunProperties/Version@git_commit"], version.permitted
        assert properties.permitted == ["RunProperties@RunEndTime"], properties.permitted


def test_compare_attributes_rejects_an_attribute_outside_the_rule_that_differs():
    """compare_attributes, known-bad: ``RunProperties@Seed`` (an int64, not a permitted
    attribute) is 7 on the baseline and 8 on the candidate."""
    with tempfile.TemporaryDirectory() as tmp:
        base, other = _runs(tmp, other_kwargs={"run_attrs": {"Seed": numpy.int64(8)}})
        report = _attributes(base, other)
        seven, eight = numpy.int64(7).tobytes(), numpy.int64(8).tobytes()
        assert report.errors == [
            f"model.hdf5:RunProperties@Seed: ('<i8', ()) {seven!r} != ('<i8', ()) {eight!r}"
        ], report.errors
        assert report.permitted == [], report.permitted


def test_compare_attributes_rejects_a_permitted_attribute_whose_dtype_differs():
    """compare_attributes, known-bad: ``RunProperties@RunEndTime`` is an int64 on the baseline
    and a float64 on the candidate; only its value may differ."""
    with tempfile.TemporaryDirectory() as tmp:
        base, other = _runs(
            tmp,
            {"run_attrs": {"RunEndTime": numpy.int64(5)}},
            {"run_attrs": {"RunEndTime": numpy.float64(5)}},
        )
        report = _attributes(base, other)
        assert report.errors == [
            "model.hdf5:RunProperties@RunEndTime: permitted attribute changed dtype or shape "
            "(('<i8', ()) != ('<f8', ())); only its value may differ"
        ], report.errors
        assert report.permitted == [], report.permitted


def test_compare_attributes_rejects_a_permitted_attribute_whose_shape_differs():
    """compare_attributes, known-bad: ``RunProperties@RunEndTime`` is a scalar int64 on the
    baseline and an array of two on the candidate."""
    with tempfile.TemporaryDirectory() as tmp:
        base, other = _runs(
            tmp,
            {"run_attrs": {"RunEndTime": numpy.int64(5)}},
            {"run_attrs": {"RunEndTime": numpy.array([5, 6], dtype="<i8")}},
        )
        report = _attributes(base, other)
        assert report.errors == [
            "model.hdf5:RunProperties@RunEndTime: permitted attribute changed dtype or shape "
            "(('<i8', ()) != ('<i8', (2,))); only its value may differ"
        ], report.errors
        assert report.permitted == [], report.permitted


def test_compare_attributes_rejects_an_attribute_on_one_side_only():
    """compare_attributes, known-bad: the candidate's ``RunProperties`` carries ``Extra`` and the
    baseline's does not."""
    with tempfile.TemporaryDirectory() as tmp:
        base, other = _runs(tmp, other_kwargs={"run_attrs": {"Extra": numpy.int64(1)}})
        report = _attributes(base, other)
        assert report.errors == [
            "model.hdf5:RunProperties: attribute names differ "
            "(only baseline [], only candidate ['Extra'])"
        ], report.errors


def test_compare_attributes_accepts_path_valued_attributes_differing_in_prefix_only():
    """compare_attributes, known-good: ``SimulationDir`` and ``OutputDir`` each embed their own
    run's directory and are otherwise equal."""
    with tempfile.TemporaryDirectory() as tmp:
        base, other = _runs(tmp, {"embed_prefix": True}, {"embed_prefix": True})
        report = _attributes(base, other)
        assert report.errors == [], report.errors
        assert sorted(report.permitted) == [
            "path-valued attribute RunProperties@OutputDir (path prefix only)",
            "path-valued attribute RunProperties@SimulationDir (path prefix only)",
        ], report.permitted


def test_compare_attributes_rejects_a_path_valued_attribute_differing_beyond_the_prefix():
    """compare_attributes, known-bad: as the path-prefix case, but each side's ``OutputDir`` has a
    one-character tag in front of its own prefix (``a:`` and ``b:``)."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        base = build_run(
            root / BASE_NAME, embed_prefix=True, run_attrs={"OutputDir": f"a:{root}/{BASE_NAME}"}
        )
        other = build_run(
            root / OTHER_NAME, embed_prefix=True, run_attrs={"OutputDir": f"b:{root}/{OTHER_NAME}"}
        )
        report = _attributes(base, other)
        left, right = f"a:{root}/{BASE_NAME}".encode()[:60], f"b:{root}/{OTHER_NAME}".encode()[:60]
        assert report.errors == [
            f"model.hdf5:RunProperties@OutputDir: ('|S1024:ascii', ()) {left!r} != "
            f"('|S1024:ascii', ()) {right!r}"
        ], report.errors


# --------------------------------------------------------------------------
# compare_hdf5_file
# --------------------------------------------------------------------------


def test_compare_hdf5_file_accepts_identical_files():
    """compare_hdf5_file, known-good: the master and the partition of two runs built alike."""
    with tempfile.TemporaryDirectory() as tmp:
        base, other = _runs(tmp)
        for rel in ("model.hdf5", "model_0.hdf5"):
            assert _file(base, other, rel).errors == [], rel


def _dataset_bytes_case(name: str, altered: bytes):
    """One byte of the ``RunProperties`` dataset ``name`` differs on the candidate."""
    with tempfile.TemporaryDirectory() as tmp:
        base, other = _runs(tmp, other_kwargs={"datasets": {name: altered}})
        assert _file(base, other).errors == [
            f"model.hdf5:RunProperties/{name}: dataset bytes differ"
        ]


def test_compare_hdf5_file_rejects_a_differing_parameters_dataset():
    """compare_hdf5_file, known-bad: one byte of ``RunProperties/Parameters`` differs."""
    _dataset_bytes_case("Parameters", PARAMETERS_ALTERED)


def test_compare_hdf5_file_rejects_a_differing_field_metadata_dataset():
    """compare_hdf5_file, known-bad: one byte of ``RunProperties/FieldMetadata`` differs."""
    _dataset_bytes_case("FieldMetadata", FIELD_METADATA_ALTERED)


def test_compare_hdf5_file_rejects_a_differing_enabled_modules_dataset():
    """compare_hdf5_file, known-bad: one byte of ``RunProperties/EnabledModules`` differs."""
    _dataset_bytes_case("EnabledModules", ENABLED_MODULES_ALTERED)


def test_compare_hdf5_file_rejects_a_snapshot_dataset_that_differs_by_a_byte():
    """compare_hdf5_file, known-bad: one byte of ``Snap000/Extra`` (not ``Galaxies``) differs."""
    with tempfile.TemporaryDirectory() as tmp:
        base, other = _runs(tmp, other_kwargs={"extra": EXTRA_ALTERED})
        assert _file(base, other, "model_0.hdf5").errors == [
            "model_0.hdf5:Snap000/Extra: dataset bytes differ"
        ]


def test_compare_hdf5_file_rejects_a_snapshot_dataset_whose_dtype_differs():
    """compare_hdf5_file, known-bad: ``Snap000/Extra`` is int32 on the baseline, int64 on the
    candidate."""
    with tempfile.TemporaryDirectory() as tmp:
        base, other = _runs(tmp, other_kwargs={"extra": EXTRA_WIDER})
        assert _file(base, other, "model_0.hdf5").errors == [
            "model_0.hdf5:Snap000/Extra: dataset dtype differs"
        ]


def test_compare_hdf5_file_rejects_a_snapshot_dataset_whose_shape_differs():
    """compare_hdf5_file, known-bad: ``Snap000/Extra`` has three elements on the baseline and
    four on the candidate."""
    with tempfile.TemporaryDirectory() as tmp:
        base, other = _runs(tmp, other_kwargs={"extra": EXTRA_LONGER})
        assert _file(base, other, "model_0.hdf5").errors == [
            "model_0.hdf5:Snap000/Extra: shape (3,) != (4,)"
        ]


def test_compare_hdf5_file_rejects_an_object_on_one_side_only():
    """compare_hdf5_file, known-bad: the candidate's partition holds a dataset ``Snap000/Extra2``
    the baseline's does not: a hard link and an object, so two errors, the link first."""
    with tempfile.TemporaryDirectory() as tmp:
        base, other = _runs(
            tmp, other_kwargs={"partition_edit": lambda f: f.create_dataset("Snap000/Extra2", (1,))}
        )
        assert _file(base, other, "model_0.hdf5").errors == [
            "model_0.hdf5:Snap000/Extra2: external link or link type differs "
            "(None != ('HardLink', '', ''))",
            "model_0.hdf5: HDF5 objects differ (only baseline [], only candidate "
            "['Snap000/Extra2'])",
        ]


def test_compare_hdf5_file_rejects_a_link_on_one_side_only():
    """compare_hdf5_file, known-bad: the candidate's master holds a soft link ``Snap000/Alias``
    to an object both hold; a soft link is not followed as an object, so one link error."""
    with tempfile.TemporaryDirectory() as tmp:
        base, other = _runs(
            tmp,
            other_kwargs={
                "master_edit": lambda f: f.__setitem__("Snap000/Alias", h5py.SoftLink("/Snap000"))
            },
        )
        assert _file(base, other).errors == [
            "model.hdf5:Snap000/Alias: external link or link type differs "
            "(None != ('SoftLink', '', '/Snap000'))"
        ]


# --------------------------------------------------------------------------
# check_provenance
# --------------------------------------------------------------------------

REFERENCE, HEAD, ANOTHER = "a" * 40, "b" * 40, "c" * 40

LEG = GATE.Leg("halos-only", "vertical", "mini-millennium", "fixed")


def _record(tree: str, **changes) -> "GATE.RunRecord":
    """A run record of ``tree`` that matches ``LEG`` and its commit, with ``changes`` applied."""
    attributes = {
        "git_commit": {"reference": REFERENCE, "head": HEAD}[tree],
        "TimestepScheme": "fixed",
        "ModelName": "halos-only",
        "SimulationName": "mini-millennium",
        **changes,
    }
    return GATE.RunRecord(tree, parity_gate.OutputRun(Path("."), ()), 0.0, attributes, [])


def _identity() -> "GATE.ReferenceIdentity":
    gate = GATE.ReferenceIdentity(("halos-only",), None)
    gate.commits = {"reference": REFERENCE, "head": HEAD}
    return gate


def _refusal(call) -> str:
    """The AssertionError message ``call`` raises; it is an error when ``call`` raises none."""
    try:
        call()
    except AssertionError as error:
        return str(error)
    raise AssertionError("the call raised no AssertionError")


def test_check_provenance_accepts_records_that_match_their_leg():
    """check_provenance, known-good: the reference record and the HEAD record each carry their
    own commit and the leg's scheme, model and simulation."""
    gate = _identity()
    for tree in ("reference", "head"):
        assert gate.check_provenance(_record(tree), LEG) is None


def _provenance_case(tree: str, key: str, value: str, expected: str):
    message = _refusal(partial(_identity().check_provenance, _record(tree, **{key: value}), LEG))
    want = f"{tree} halos_only__vertical__fixed: RunProperties {key} is {value!r}, expected "
    assert message == want + f"{expected!r}", message


def test_check_provenance_rejects_another_commit():
    """check_provenance, known-bad: the HEAD record's ``git_commit`` is a third commit."""
    _provenance_case("head", "git_commit", ANOTHER, HEAD)


def test_check_provenance_rejects_the_head_record_carrying_the_reference_commit():
    """check_provenance, known-bad: the HEAD record's ``git_commit`` is the reference's."""
    _provenance_case("head", "git_commit", REFERENCE, HEAD)


def test_check_provenance_rejects_the_reference_record_carrying_the_head_commit():
    """check_provenance, known-bad: the reference record's ``git_commit`` is HEAD's."""
    _provenance_case("reference", "git_commit", HEAD, REFERENCE)


def test_check_provenance_rejects_another_timestep_scheme():
    """check_provenance, known-bad: the record ran ``dynamic``, the leg is ``fixed``."""
    _provenance_case("head", "TimestepScheme", "dynamic", "fixed")


def test_check_provenance_rejects_another_model():
    """check_provenance, known-bad: the record ran ``sage16``, the leg is ``halos-only``."""
    _provenance_case("head", "ModelName", "sage16", "halos-only")


def test_check_provenance_rejects_another_simulation():
    """check_provenance, known-bad: the record ran the horizontal package."""
    _provenance_case("head", "SimulationName", "mini-millennium-horizontal", "mini-millennium")


# --------------------------------------------------------------------------
# run_manual_gate
# --------------------------------------------------------------------------


def stage_passes():
    pass


def stage_fails():
    raise AssertionError("deliberate failure")


def stage_skips():
    raise TestSkipped("deliberate skip")


def stage_not_applicable():
    raise TestNotApplicable("deliberate not applicable")


def stage_raises():
    raise RuntimeError("deliberate error")


def stage_warns():
    return "deliberate warning"


def _gate_run(tmp: str, stages: list):
    """(status, console output, log path) of ``run_manual_gate`` over ``stages``."""
    log_path = Path(tmp) / "logs" / "gate.log"
    console = io.StringIO()
    with contextlib.redirect_stdout(console):
        status = parity_gate.run_manual_gate(stages, "Controls", log_path, "controls target")
    return status, console.getvalue(), log_path


def test_run_manual_gate_returns_zero_when_every_stage_passes():
    """run_manual_gate, known-good: two passing stages return 0 and close with ``PASS:``."""
    with tempfile.TemporaryDirectory() as tmp:
        status, output, log_path = _gate_run(tmp, [stage_passes, stage_passes])
        assert status == 0, output
        assert output.count("MIMIC_RESULT: PASS stage_passes") == 2, output
        assert "\nPASS: controls target (log: " in output, output
        assert "MIMIC_RESULT: FAIL" not in output and "MIMIC_RESULT: WARN" not in output, output
        assert log_path.read_text() == output, "the log file does not hold the console output"


def test_run_manual_gate_fails_on_a_failing_stage():
    """run_manual_gate, known-bad: a failing stage between two passing ones returns non-zero,
    names that stage in a ``MIMIC_RESULT: FAIL`` marker, and closes with the ``FAIL:`` line."""
    with tempfile.TemporaryDirectory() as tmp:
        status, output, _ = _gate_run(tmp, [stage_passes, stage_fails, stage_passes])
        assert status != 0, output
        assert "MIMIC_RESULT: FAIL stage_fails -- deliberate failure" in output, output
        assert output.count("MIMIC_RESULT: PASS stage_passes") == 2, output
        assert "\nFAIL: controls target (log: " in output, output


def _stage_that_the_runner_alone_accepts(stage) -> None:
    """The runner returns 0 for ``stage`` (so a non-zero gate status is the gate's own rule)."""
    with contextlib.redirect_stdout(io.StringIO()):
        assert run_test_suite([stage], "runner alone") == 0


def test_run_manual_gate_fails_on_a_skipped_stage():
    """run_manual_gate, known-bad: a stage raising ``TestSkipped`` runs, and the gate returns
    non-zero with its own ``FAIL:`` line, though the runner alone returns 0."""
    _stage_that_the_runner_alone_accepts(stage_skips)
    with tempfile.TemporaryDirectory() as tmp:
        status, output, _ = _gate_run(tmp, [stage_skips])
        assert "MIMIC_RESULT: SKIP stage_skips" in output, output
        assert status != 0, output
        assert "FAIL: a stage was skipped or not applicable; every stage must run" in output


def test_run_manual_gate_fails_on_a_not_applicable_stage():
    """run_manual_gate, known-bad: a stage raising ``TestNotApplicable`` runs, and the gate
    returns non-zero with its own ``FAIL:`` line, though the runner alone returns 0."""
    _stage_that_the_runner_alone_accepts(stage_not_applicable)
    with tempfile.TemporaryDirectory() as tmp:
        status, output, _ = _gate_run(tmp, [stage_not_applicable])
        assert "MIMIC_RESULT: NA stage_not_applicable" in output, output
        assert status != 0, output
        assert "FAIL: a stage was skipped or not applicable; every stage must run" in output


def test_run_manual_gate_fails_on_a_stage_raising_a_plain_exception():
    """run_manual_gate, known-bad: a stage raising ``RuntimeError`` returns non-zero and is an
    ``ERROR`` marker."""
    with tempfile.TemporaryDirectory() as tmp:
        status, output, _ = _gate_run(tmp, [stage_raises])
        assert status != 0, output
        assert "MIMIC_RESULT: ERROR stage_raises -- deliberate error" in output, output


def test_run_manual_gate_surfaces_a_warning_without_failing():
    """run_manual_gate, known-good: a stage returning a string returns 0, with a ``WARN`` marker
    and the gate's own ``WARN:`` line."""
    with tempfile.TemporaryDirectory() as tmp:
        status, output, _ = _gate_run(tmp, [stage_warns])
        assert status == 0, output
        assert "MIMIC_RESULT: WARN stage_warns -- deliberate warning" in output, output
        assert "WARN: see the MIMIC_RESULT: WARN line(s) above" in output, output


# --------------------------------------------------------------------------
# committed_run_file and redirect_output
# --------------------------------------------------------------------------


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)
    return done.stdout.strip()


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", ".")
    _git(repo, "commit", "--quiet", "--no-gpg-sign", "--allow-empty", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


#: The run file of a leg of the ``halos-only`` model on the vertical or horizontal package, as
#: the gate names it.
VERTICAL_RUN_FILE = "models/halos-only/input/halos-only_mini-millennium.yaml"
HORIZONTAL_RUN_FILE = "models/halos-only/input/halos-only_mini-millennium-horizontal.yaml"
SAGE16_RUN_FILE = "models/sage16/input/sage16_mini-millennium.yaml"
SAGE16_HORIZONTAL_RUN_FILE = "models/sage16/input/sage16_mini-millennium-horizontal.yaml"

RUN_TEXT = "model:\n  name: halos-only\noutput:\n  output_directory: output/own\n  format: hdf5\n"
REDIRECTED = (
    "model:\n  name: halos-only\noutput:\n  output_directory: output/identity\n  format: hdf5\n"
)


def _run_file_repo(parent: Path) -> tuple[Path, str, str]:
    """A repository with two commits (reference, HEAD) and four run files.

    The vertical halos-only file is the same text at both; the horizontal one changes between
    them; the vertical sage16 file has no ``output_directory`` line and the horizontal sage16 one
    has two.
    """
    repo = parent / "repo"
    (repo / "models" / "halos-only" / "input").mkdir(parents=True)
    (repo / "models" / "sage16" / "input").mkdir(parents=True)
    with mock.patch.dict(os.environ, GIT_ENV):  # the repository never sees the ambient identity
        _git(repo, "init", "--quiet")
        (repo / VERTICAL_RUN_FILE).write_text(RUN_TEXT)
        (repo / HORIZONTAL_RUN_FILE).write_text(RUN_TEXT)
        (repo / SAGE16_RUN_FILE).write_text("model:\n  name: sage16\n")
        (repo / SAGE16_HORIZONTAL_RUN_FILE).write_text(
            RUN_TEXT + "  output_directory: output/two\n"
        )
        reference = _commit(repo, "reference")
        (repo / HORIZONTAL_RUN_FILE).write_text(RUN_TEXT.replace("format: hdf5", "format: binary"))
        return repo, reference, _commit(repo, "head")


@contextlib.contextmanager
def _gate_git_in(repo: Path):
    """The gate module's ``git`` name running in ``repo``; yields the mock to assert it was used."""
    stub = mock.Mock(wraps=partial(parity_gate.git, cwd=repo))
    with mock.patch.dict(os.environ, GIT_ENV), mock.patch.object(GATE, "git", stub):
        yield stub


def _leg(model: str, simulation: str) -> "GATE.Leg":
    layout = "horizontal" if simulation.endswith("-horizontal") else "vertical"
    return GATE.Leg(model, layout, simulation, "fixed")


def test_committed_run_file_accepts_a_run_file_that_is_the_same_at_both_commits():
    """committed_run_file, known-good: the vertical ``halos-only`` run file is the same text at
    the reference and at HEAD and is returned; redirect_output, known-good: it is then
    redirected with only the ``output_directory`` line changed."""
    with tempfile.TemporaryDirectory() as tmp:
        repo, reference, head = _run_file_repo(Path(tmp))
        leg = _leg("halos-only", "mini-millennium")
        with _gate_git_in(repo) as git_mock:
            text = GATE.committed_run_file(leg, reference, head)
            assert git_mock.called, "the gate's git was not the one patched"
        assert text == RUN_TEXT, text
        redirected = GATE.redirect_output(text, leg.run_file)
        before, after = RUN_TEXT.splitlines(), redirected.splitlines()
        assert len(before) == len(after), redirected
        changed = [(a, b) for a, b in zip(before, after, strict=True) if a != b]
        assert changed == [
            ("  output_directory: output/own", "  output_directory: output/identity")
        ]
        assert redirected == REDIRECTED, redirected


def test_committed_run_file_refuses_a_run_file_that_differs_between_the_commits():
    """committed_run_file, known-bad: the horizontal ``halos-only`` run file changed between the
    reference and HEAD."""
    with tempfile.TemporaryDirectory() as tmp:
        repo, reference, head = _run_file_repo(Path(tmp))
        leg = _leg("halos-only", "mini-millennium-horizontal")
        with _gate_git_in(repo) as git_mock:
            message = _refusal(partial(GATE.committed_run_file, leg, reference, head))
            assert git_mock.called, "the gate's git was not the one patched"
        assert message == f"{HORIZONTAL_RUN_FILE} differs between the reference and HEAD", message


def test_redirect_output_refuses_a_run_file_with_no_output_directory_line():
    """redirect_output, known-bad: the committed ``sage16`` run file has no ``output_directory``
    line (the file is read back by committed_run_file, the same text at both commits)."""
    with tempfile.TemporaryDirectory() as tmp:
        repo, reference, head = _run_file_repo(Path(tmp))
        leg = _leg("sage16", "mini-millennium")
        with _gate_git_in(repo) as git_mock:
            text = GATE.committed_run_file(leg, reference, head)
            assert git_mock.called, "the gate's git was not the one patched"
        message = _refusal(partial(GATE.redirect_output, text, leg.run_file))
        assert message == f"{SAGE16_RUN_FILE}: output_directory matched 0 time(s), expected 1"


def test_redirect_output_refuses_a_run_file_with_two_output_directory_lines():
    """redirect_output, known-bad: the committed horizontal ``sage16`` run file has two
    ``output_directory`` lines."""
    with tempfile.TemporaryDirectory() as tmp:
        repo, reference, head = _run_file_repo(Path(tmp))
        leg = _leg("sage16", "mini-millennium-horizontal")
        with _gate_git_in(repo) as git_mock:
            text = GATE.committed_run_file(leg, reference, head)
            assert git_mock.called, "the gate's git was not the one patched"
        message = _refusal(partial(GATE.redirect_output, text, leg.run_file))
        expected = f"{SAGE16_HORIZONTAL_RUN_FILE}: output_directory matched 2 time(s), expected 1"
        assert message == expected, message


# --------------------------------------------------------------------------
# resolve_reference
# --------------------------------------------------------------------------


def _history_repo(parent: Path) -> dict:
    """A repository whose main line is ``first``, ``second``, ``third`` (HEAD) and whose branch
    ``side`` holds ``sibling``, a commit on ``first`` that is not an ancestor of HEAD; HEAD is
    back on the main line. Returns the repository and each commit's hash, from ``git rev-parse``."""
    repo = parent / "repo"
    repo.mkdir()
    _git(repo, "init", "--quiet")
    main = _git(repo, "symbolic-ref", "--short", "HEAD")
    hashes = {"repo": repo}
    for name in ("first", "second", "third"):
        (repo / f"{name}.txt").write_text(name)
        _commit(repo, name)
        hashes[name] = _git(repo, "rev-parse", "HEAD")
        if name == "first":
            _git(repo, "checkout", "--quiet", "-b", "side")
            (repo / "sibling.txt").write_text("sibling")
            _commit(repo, "sibling")
            hashes["sibling"] = _git(repo, "rev-parse", "HEAD")
            _git(repo, "checkout", "--quiet", main)
    return hashes


def test_resolve_reference_accepts_an_ancestor_of_head():
    """resolve_reference, known-good: ``second`` (an ancestor of HEAD) and ``first``, by hash
    and by the abbreviated hash, give (its hash, HEAD's hash); a passing commit check is called
    once with that pair."""
    with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, GIT_ENV):
        commits = _history_repo(Path(tmp))
        repo = commits["repo"]
        for name in ("first", "second"):
            expected = (commits[name], commits["third"])
            assert parity_gate.resolve_reference(commits[name], repo=repo) == expected
            assert parity_gate.resolve_reference(commits[name][:10], repo=repo) == expected
        check = mock.Mock()
        found = parity_gate.resolve_reference(commits["second"], (check,), repo=repo)
        assert found == (commits["second"], commits["third"]), found
        check.assert_called_once_with(commits["second"], commits["third"])


def test_resolve_reference_refuses_a_commit_that_is_not_an_ancestor_of_head():
    """resolve_reference, known-bad: ``sibling`` is a commit on a branch HEAD has left."""
    with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, GIT_ENV):
        commits = _history_repo(Path(tmp))
        message = _refusal(
            partial(parity_gate.resolve_reference, commits["sibling"], repo=commits["repo"])
        )
        expected = f"reference {commits['sibling']} is not an ancestor of HEAD {commits['third']}"
        assert message == expected, message


def test_resolve_reference_refuses_a_value_that_is_not_a_commit():
    """resolve_reference, known-bad: ``no-such-commit`` names nothing in the repository."""
    with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, GIT_ENV):
        commits = _history_repo(Path(tmp))
        message = _refusal(
            partial(parity_gate.resolve_reference, "no-such-commit", repo=commits["repo"])
        )
        assert message == "reference 'no-such-commit' is not a commit in this repository", message


def test_resolve_reference_refuses_when_a_commit_check_fails():
    """resolve_reference, known-bad: an ancestor of HEAD, but the second of two commit checks
    raises; its message is the refusal and the first check ran."""
    with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, GIT_ENV):
        commits = _history_repo(Path(tmp))

        def failing(reference, head):
            raise AssertionError(f"deliberate refusal of {reference[:7]}")

        passing = mock.Mock()
        message = _refusal(
            partial(
                parity_gate.resolve_reference,
                commits["second"],
                (passing, failing),
                repo=commits["repo"],
            )
        )
        assert message == f"deliberate refusal of {commits['second'][:7]}", message
        passing.assert_called_once_with(commits["second"], commits["third"])


TESTS = [
    test_compare_outputs_accepts_identical_runs,
    test_compare_outputs_permits_the_named_provenance_differences,
    test_compare_outputs_accepts_two_worktrees_differing_only_in_path_prefix,
    test_compare_outputs_rejects_metadata_text_differing_beyond_the_path_prefix,
    test_compare_outputs_rejects_another_metadata_file_that_differs,
    test_compare_outputs_permits_a_version_info_that_differs,
    test_compare_outputs_rejects_a_version_info_that_is_not_an_object,
    test_compare_outputs_rejects_a_non_hdf5_file_on_one_side_only,
    test_compare_outputs_rejects_a_non_hdf5_non_metadata_file_that_differs,
    test_compare_outputs_reports_two_runs_with_no_galaxy_rows,
    test_compare_attributes_permits_the_attributes_the_rule_names,
    test_compare_attributes_rejects_an_attribute_outside_the_rule_that_differs,
    test_compare_attributes_rejects_a_permitted_attribute_whose_dtype_differs,
    test_compare_attributes_rejects_a_permitted_attribute_whose_shape_differs,
    test_compare_attributes_rejects_an_attribute_on_one_side_only,
    test_compare_attributes_accepts_path_valued_attributes_differing_in_prefix_only,
    test_compare_attributes_rejects_a_path_valued_attribute_differing_beyond_the_prefix,
    test_compare_hdf5_file_accepts_identical_files,
    test_compare_hdf5_file_rejects_a_differing_parameters_dataset,
    test_compare_hdf5_file_rejects_a_differing_field_metadata_dataset,
    test_compare_hdf5_file_rejects_a_differing_enabled_modules_dataset,
    test_compare_hdf5_file_rejects_a_snapshot_dataset_that_differs_by_a_byte,
    test_compare_hdf5_file_rejects_a_snapshot_dataset_whose_dtype_differs,
    test_compare_hdf5_file_rejects_a_snapshot_dataset_whose_shape_differs,
    test_compare_hdf5_file_rejects_an_object_on_one_side_only,
    test_compare_hdf5_file_rejects_a_link_on_one_side_only,
    test_check_provenance_accepts_records_that_match_their_leg,
    test_check_provenance_rejects_another_commit,
    test_check_provenance_rejects_the_head_record_carrying_the_reference_commit,
    test_check_provenance_rejects_the_reference_record_carrying_the_head_commit,
    test_check_provenance_rejects_another_timestep_scheme,
    test_check_provenance_rejects_another_model,
    test_check_provenance_rejects_another_simulation,
    test_run_manual_gate_returns_zero_when_every_stage_passes,
    test_run_manual_gate_fails_on_a_failing_stage,
    test_run_manual_gate_fails_on_a_skipped_stage,
    test_run_manual_gate_fails_on_a_not_applicable_stage,
    test_run_manual_gate_fails_on_a_stage_raising_a_plain_exception,
    test_run_manual_gate_surfaces_a_warning_without_failing,
    test_committed_run_file_accepts_a_run_file_that_is_the_same_at_both_commits,
    test_committed_run_file_refuses_a_run_file_that_differs_between_the_commits,
    test_redirect_output_refuses_a_run_file_with_no_output_directory_line,
    test_redirect_output_refuses_a_run_file_with_two_output_directory_lines,
    test_resolve_reference_accepts_an_ancestor_of_head,
    test_resolve_reference_refuses_a_commit_that_is_not_an_ancestor_of_head,
    test_resolve_reference_refuses_a_value_that_is_not_a_commit,
    test_resolve_reference_refuses_when_a_commit_check_fails,
]

if __name__ == "__main__":
    sys.exit(
        run_test_suite(
            TESTS, "Reference-identity gate controls (test_reference_identity_controls.py)"
        )
    )
