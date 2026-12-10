#!/usr/bin/env python3

"""
Unit tests for the SAGE-native HDF5 reader (plot/mimic-plot/sage_native_hdf5.py).

Covers:
  - SAGE -> Mimic field renames (IntraClusterStars -> ICS, etc.)
  - Vector field reconstruction from Posx/Posy/Posz and friends
  - SfrDisk + SfrBulge -> StarFormationRate aggregation
  - SnapNum always populated even if SAGE did not export it
  - Mimic-only fields stay zero-filled when SAGE omits them
  - Per-rank file iteration <base>_<N>.hdf5
  - Optional master file <base>.hdf5 with Core_<N>/Snap_<M>/... layout
  - Per-snapshot array fields (schema metadata_type float_per_snapshot or
    double_per_snapshot): a two-dimensional dataset of the field's width is read into
    it; another width, or a one-dimensional dataset, is refused through
    read_data_sage_native naming the field and both widths, a length-3 array included,
    from a per-rank file and from a master file;
    a vec3 field with a mis-shaped dataset of its name still yields no data
  - The plotting engine's snapshot and evolution stages report that refusal (the message, then
    exit status 1) instead of skipping the plots as having no data

Skipped when h5py is unavailable.
"""

import contextlib
import importlib.util
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

# Make the mimic-plot package importable from this tests/ subdirectory
HERE = os.path.dirname(os.path.abspath(__file__))
MIMIC_PLOT_DIR = os.path.dirname(HERE)
REPO_ROOT = os.path.dirname(os.path.dirname(MIMIC_PLOT_DIR))
sys.path.insert(0, MIMIC_PLOT_DIR)
sys.path.insert(0, os.path.join(REPO_ROOT, "tests"))

import numpy as np
from framework import TestSkipped, run_test_suite
from output_schema import dtype_from_schema, load_schema

try:
    import h5py

    HAVE_H5PY = True
except ImportError:
    HAVE_H5PY = False


SAGE_FIELDS_TEMPLATE = {
    # Identically-named scalar fields
    "Type": np.int32,
    "Mvir": np.float32,
    "CentralMvir": np.float32,
    "Rvir": np.float32,
    "Vvir": np.float32,
    "Vmax": np.float32,
    "ColdGas": np.float32,
    "HotGas": np.float32,
    "StellarMass": np.float32,
    "BulgeMass": np.float32,
    "BlackHoleMass": np.float32,
    # Renamed fields
    "IntraClusterStars": np.float32,  # -> ICS
    "EjectedMass": np.float32,  # -> EjectedGas
    "MetalsIntraClusterStars": np.float32,  # -> MetalsICS
    "MetalsEjectedMass": np.float32,  # -> MetalsEjectedGas
    "OutflowRate": np.float32,  # -> SupernovaOutflowRate
    "DiskRadius": np.float32,  # -> DiskScaleRadius
    "GalaxyIndex": np.int64,  # -> UniqueGalaxyID
    "CentralGalaxyIndex": np.int64,  # -> UniqueCentralGalaxyID
    "SimulationHaloIndex": np.int64,  # -> MostBoundID
    # SFR split
    "SfrDisk": np.float32,
    "SfrBulge": np.float32,
    # Vector components
    "Posx": np.float32,
    "Posy": np.float32,
    "Posz": np.float32,
    "Velx": np.float32,
    "Vely": np.float32,
    "Velz": np.float32,
    "Spinx": np.float32,
    "Spiny": np.float32,
    "Spinz": np.float32,
}


def _require_h5py():
    """Skip the SAGE-native tests when the optional HDF5 dependency is absent."""
    if not HAVE_H5PY:
        raise TestSkipped("h5py not installed")


def _populate_snap_group(group, n, snap, fnr, include_snapnum=True):
    """Write a Snap_<snap> group's worth of SAGE-style datasets."""
    rng = np.random.default_rng(snap * 1000 + fnr)
    for name, dtype in SAGE_FIELDS_TEMPLATE.items():
        if np.issubdtype(dtype, np.integer):
            group.create_dataset(name, data=np.arange(n, dtype=dtype) + fnr * n)
        else:
            group.create_dataset(name, data=rng.uniform(0.1, 5.0, n).astype(dtype))
    # Make SfrDisk/SfrBulge deterministic so the assertion is exact
    group["SfrDisk"][:] = np.full(n, 1.25, dtype=np.float32)
    group["SfrBulge"][:] = np.full(n, 0.75, dtype=np.float32)
    if include_snapnum:
        group.create_dataset("SnapNum", data=np.full(n, snap, dtype=np.int32))


def _build_params(tmpdir, num_simulation_tree_files=4):
    """Build a minimal params dict + a_list file for SnapshotRedshiftMapper."""
    a_list = os.path.join(tmpdir, "fake.a_list")
    with open(a_list, "w") as f:
        for i in range(64):
            a = 1.0 / (1.0 + (63 - i) * 0.1)
            f.write(f"{a}\n")
    return {
        "Hubble_h": 0.73,
        "BoxSize": 62.5,
        "FirstFile": 0,
        "LastFile": 1,
        "NumSimulationTreeFiles": num_simulation_tree_files,
        "OutputFileBaseName": "model",
        "FileWithSnapList": a_list,
        "LastSnapshotNr": 63,
        "_input_format": "sage-hdf5",
    }


def _write_output_schema(tmpdir, extra_fields=()):
    """Write the Mimic schema required by the SAGE-native adapter tests.

    extra_fields: further (name, numpy_type, shape, metadata_type) entries appended to the
    record. The base fields carry no metadata_type, which the reader does not need for them.
    """
    fields = [
        ("SnapNum", "int32", []),
        ("Type", "int32", []),
        ("UniqueGalaxyID", "int64", []),
        ("UniqueCentralGalaxyID", "int64", []),
        ("Len", "int32", []),
        ("Mvir", "float32", []),
        ("deltaMvir", "float32", []),
        ("CentralMvir", "float32", []),
        ("Rvir", "float32", []),
        ("Vvir", "float32", []),
        ("Vmax", "float32", []),
        ("Pos", "float32", [3]),
        ("Vel", "float32", [3]),
        ("Spin", "float32", [3]),
        ("HaloBaryonFraction", "float32", []),
        ("ColdGas", "float32", []),
        ("HotGas", "float32", []),
        ("EjectedGas", "float32", []),
        ("StellarMass", "float32", []),
        ("BulgeMass", "float32", []),
        ("ICS", "float32", []),
        ("StarFormationRate", "float32", []),
        ("MetalsICS", "float32", []),
        ("MetalsEjectedGas", "float32", []),
        ("BlackHoleMass", "float32", []),
        ("SupernovaOutflowRate", "float32", []),
        ("DiskScaleRadius", "float32", []),
        ("MostBoundID", "int64", []),
    ]
    metadata_types = {name: metadata_type for name, _, _, metadata_type in extra_fields}
    fields += [(name, dtype, shape) for name, dtype, shape, _ in extra_fields]
    # Offsets are intentionally fake (stride-8). All callers pass binary=False
    # (HDF5 mode), where dtype_from_schema ignores offset and itemsize entirely.
    schema_fields = [
        {
            "name": name,
            "numpy_type": dtype,
            "shape": shape,
            "offset": idx * 8,
            "units": "",
            "description": "",
        }
        for idx, (name, dtype, shape) in enumerate(fields)
    ]
    for entry in schema_fields:
        if entry["name"] in metadata_types:
            entry["metadata_type"] = metadata_types[entry["name"]]
    metadata_dir = os.path.join(tmpdir, "metadata")
    os.makedirs(metadata_dir, exist_ok=True)
    with open(os.path.join(metadata_dir, "output_schema.json"), "w") as f:
        import json

        json.dump(
            {
                "schema_version": 1,
                "record": {"binary_record_size": len(fields) * 8},
                "fields": schema_fields,
            },
            f,
        )


@unittest.skipUnless(HAVE_H5PY, "h5py not installed")
class TestSagePerRankRead(unittest.TestCase):
    def test_rename_vector_sfr_snapnum_and_defaults(self):
        import sage_native_hdf5

        snapshot = 63
        with tempfile.TemporaryDirectory() as tmp:
            _write_output_schema(tmp)
            # 2 per-rank SAGE files (all files on disk are read)
            for fnr in (0, 1):
                with h5py.File(os.path.join(tmp, f"model_{fnr}.hdf5"), "w") as f:
                    _populate_snap_group(
                        f.create_group(f"Snap_{snapshot}"),
                        n=4,
                        snap=snapshot,
                        fnr=fnr,
                        include_snapnum=False,
                    )

            # NumSimulationTreeFiles is intentionally wrong (input-tree count in
            # a real SAGE .par file) — volume must come from disk, not this param.
            params = _build_params(tmp, num_simulation_tree_files=8)
            model_path = os.path.join(tmp, "model_z0.000")  # z=0 -> snap 63

            galaxies, volume, metadata = sage_native_hdf5.read_data_sage_native(
                model_path, first_file=0, last_file=1, params=params
            )

            self.assertEqual(
                galaxies.dtype,
                dtype_from_schema(load_schema(tmp), binary=False),
            )
            self.assertEqual(len(galaxies), 8)
            # Renamed fields are populated (non-zero)
            self.assertTrue(np.all(galaxies.ICS > 0.0))
            self.assertTrue(np.all(galaxies.EjectedGas > 0.0))
            self.assertTrue(np.all(galaxies.DiskScaleRadius > 0.0))
            self.assertTrue(np.all(galaxies.SupernovaOutflowRate > 0.0))
            # Vector reconstruction
            self.assertEqual(galaxies.Pos.shape, (8, 3))
            self.assertEqual(galaxies.Vel.shape, (8, 3))
            self.assertEqual(galaxies.Spin.shape, (8, 3))
            # SFR combination is exact
            np.testing.assert_allclose(galaxies.StarFormationRate, 2.0)
            # SnapNum is populated even though SAGE did not write it
            self.assertTrue(np.all(galaxies.SnapNum == snapshot))
            # Mimic-only fields default to zero
            self.assertTrue(np.all(galaxies.Len == 0))
            self.assertTrue(np.all(galaxies.deltaMvir == 0.0))
            self.assertTrue(np.all(galaxies.HaloBaryonFraction == 0.0))
            # All 2 files on disk were read -> full volume (disk discovery,
            # NOT NumSimulationTreeFiles which is 8 here but means input trees)
            self.assertAlmostEqual(volume, 62.5**3, places=2)
            self.assertEqual(metadata["snapshot"], snapshot)
            self.assertEqual(metadata["good_files"], 2)

    def test_partial_read_volume_fraction(self):
        """Reading a subset of per-rank files gives the correct volume fraction."""
        import sage_native_hdf5

        snapshot = 63
        with tempfile.TemporaryDirectory() as tmp:
            _write_output_schema(tmp)
            # 4 per-rank files on disk, but only read the first 2
            for fnr in range(4):
                with h5py.File(os.path.join(tmp, f"model_{fnr}.hdf5"), "w") as f:
                    _populate_snap_group(
                        f.create_group(f"Snap_{snapshot}"), n=3, snap=snapshot, fnr=fnr
                    )

            params = _build_params(tmp, num_simulation_tree_files=99)
            model_path = os.path.join(tmp, "model_z0.000")

            _, volume, metadata = sage_native_hdf5.read_data_sage_native(
                model_path, first_file=0, last_file=1, params=params
            )

            # 2 of 4 files read -> half the volume
            self.assertAlmostEqual(volume, 62.5**3 * 2 / 4, places=2)
            self.assertEqual(metadata["good_files"], 2)


@unittest.skipUnless(HAVE_H5PY, "h5py not installed")
class TestSageMasterFileRead(unittest.TestCase):
    def test_master_file_with_core_subgroups(self):
        import sage_native_hdf5

        snapshot = 63
        with tempfile.TemporaryDirectory() as tmp:
            _write_output_schema(tmp)
            # Build a master file with two Core_<N>/Snap_<snapshot> subgroups.
            # SAGE's real master file uses external links; for testing the
            # consumer logic the equivalent direct subgroup layout suffices.
            master_path = os.path.join(tmp, "model.hdf5")
            with h5py.File(master_path, "w") as f:
                for core_idx in (0, 1, 2):
                    core_g = f.create_group(f"Core_{core_idx}")
                    snap_g = core_g.create_group(f"Snap_{snapshot}")
                    _populate_snap_group(snap_g, n=5, snap=snapshot, fnr=core_idx)

            params = _build_params(tmp, num_simulation_tree_files=3)
            model_path = os.path.join(tmp, "model_z0.000")

            galaxies, volume, metadata = sage_native_hdf5.read_data_sage_native(
                model_path, first_file=0, last_file=2, params=params
            )

            # 3 cores * 5 galaxies = 15
            self.assertEqual(len(galaxies), 15)
            self.assertEqual(
                galaxies.dtype,
                dtype_from_schema(load_schema(tmp), binary=False),
            )
            self.assertTrue(np.all(galaxies.SnapNum == snapshot))
            self.assertEqual(metadata["good_files"], 3)
            # Master file has 3 Core_ groups, all 3 read -> full volume
            # (NumSimulationTreeFiles=3 here but that is coincidental; the
            # count comes from the file itself, not from params)
            self.assertAlmostEqual(volume, 62.5**3, places=2)


#: Per-snapshot array fields of the synthetic schema (one of length 3, the shape of a vec3),
#: and a vec3 field that has no x/y/z split in SAGE, so a dataset of its own name is read
#: into it directly.
ARRAY_FIELD = "History"
ARRAY_LENGTH = 64
SHORT_ARRAY_FIELD = "ShortHistory"
VEC3_FIELD = "Direction"
ARRAY_SCHEMA_FIELDS = (
    (ARRAY_FIELD, "float32", [ARRAY_LENGTH], "float_per_snapshot"),
    (SHORT_ARRAY_FIELD, "float64", [3], "double_per_snapshot"),
    (VEC3_FIELD, "float32", [3], "vec3_float"),
)


@unittest.skipUnless(HAVE_H5PY, "h5py not installed")
class TestSageArrayWidth(unittest.TestCase):
    """A per-snapshot array field reads a dataset of its width and refuses any other."""

    snapshot = 63
    ngal = 4

    def _read(self, tmp, array_data=None, vec3_data=None, short_data=None):
        """Write one per-rank file holding the given datasets and read it as mimic-plot does."""
        import sage_native_hdf5

        _write_output_schema(tmp, extra_fields=ARRAY_SCHEMA_FIELDS)
        with h5py.File(os.path.join(tmp, "model_0.hdf5"), "w") as f:
            group = f.create_group(f"Snap_{self.snapshot}")
            _populate_snap_group(group, n=self.ngal, snap=self.snapshot, fnr=0)
            if array_data is not None:
                group.create_dataset(ARRAY_FIELD, data=array_data)
            if vec3_data is not None:
                group.create_dataset(VEC3_FIELD, data=vec3_data)
            if short_data is not None:
                group.create_dataset(SHORT_ARRAY_FIELD, data=short_data)
        return sage_native_hdf5.read_data_sage_native(
            os.path.join(tmp, "model_z0.000"),
            first_file=0,
            last_file=0,
            params=_build_params(tmp),
        )

    def _history(self, width):
        values = np.arange(self.ngal * width, dtype=np.float32)
        return values.reshape(self.ngal, width) + 1.0

    def test_matching_width_is_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            history = self._history(ARRAY_LENGTH)
            galaxies, _, metadata = self._read(tmp, array_data=history)
            self.assertEqual(galaxies[ARRAY_FIELD].shape, (self.ngal, ARRAY_LENGTH))
            np.testing.assert_array_equal(galaxies[ARRAY_FIELD], history)
            # The fields around it read as they do without the array
            np.testing.assert_allclose(galaxies.StarFormationRate, 2.0)
            self.assertTrue(np.all(galaxies.ICS > 0.0))
            self.assertEqual(metadata["ngals"], self.ngal)

    def test_other_width_is_refused_naming_field_and_widths(self):
        import sage_native_hdf5

        for width in (ARRAY_LENGTH - 14, ARRAY_LENGTH + 1):
            with self.subTest(width=width), tempfile.TemporaryDirectory() as tmp:
                with self.assertRaises(sage_native_hdf5.SageNativeWidthError) as caught:
                    self._read(tmp, array_data=self._history(width))
                message = str(caught.exception)
                self.assertIn(f"'{ARRAY_FIELD}'", message)
                self.assertIn(f"width {width}", message)
                self.assertIn(f"width {ARRAY_LENGTH}", message)
                print(f"  ✓ width {width} refused: {message}")

    def test_one_dimensional_dataset_is_refused(self):
        import sage_native_hdf5

        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(sage_native_hdf5.SageNativeWidthError) as caught:
                self._read(tmp, array_data=np.ones(self.ngal, dtype=np.float32))
            message = str(caught.exception)
            self.assertIn(f"'{ARRAY_FIELD}'", message)
            self.assertIn("width 1", message)
            self.assertIn(f"width {ARRAY_LENGTH}", message)

    def test_length_three_array_is_checked(self):
        """A length-3 array is known by its metadata_type, not its shape, and width-checked."""
        import sage_native_hdf5

        with tempfile.TemporaryDirectory() as tmp:
            short = self._history(3).astype(np.float64)
            galaxies, _, _ = self._read(tmp, short_data=short)
            np.testing.assert_array_equal(galaxies[SHORT_ARRAY_FIELD], short)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(sage_native_hdf5.SageNativeWidthError) as caught:
                self._read(tmp, short_data=np.ones((self.ngal, 2)))
            message = str(caught.exception)
            self.assertIn(f"'{SHORT_ARRAY_FIELD}'", message)
            self.assertIn("width 2", message)
            self.assertIn("width 3", message)
            print(f"  ✓ length-3 array, width 2 refused: {message}")

    def test_master_file_refusal_reaches_caller(self):
        """A wrong width in a master file's Core_0/Snap_<N> passes its file handler too."""
        import sage_native_hdf5

        with tempfile.TemporaryDirectory() as tmp:
            _write_output_schema(tmp, extra_fields=ARRAY_SCHEMA_FIELDS)
            with h5py.File(os.path.join(tmp, "model.hdf5"), "w") as f:
                group = f.create_group("Core_0").create_group(f"Snap_{self.snapshot}")
                _populate_snap_group(group, n=self.ngal, snap=self.snapshot, fnr=0)
                group.create_dataset(ARRAY_FIELD, data=self._history(ARRAY_LENGTH - 1))
            with self.assertRaises(sage_native_hdf5.SageNativeWidthError) as caught:
                sage_native_hdf5.read_data_sage_native(
                    os.path.join(tmp, "model_z0.000"),
                    first_file=0,
                    last_file=0,
                    params=_build_params(tmp),
                )
            message = str(caught.exception)
            self.assertIn("/Core_0/", message)
            self.assertIn(f"'{ARRAY_FIELD}'", message)
            self.assertIn(f"width {ARRAY_LENGTH - 1}", message)
            self.assertIn(f"width {ARRAY_LENGTH}", message)
            print(f"  ✓ master file, width {ARRAY_LENGTH - 1} refused: {message}")

    def test_refusal_is_not_a_reader_error(self):
        """The refusal passes the per-file (OSError, KeyError, ValueError) handlers."""
        import sage_native_hdf5

        self.assertFalse(
            issubclass(sage_native_hdf5.SageNativeWidthError, (OSError, KeyError, ValueError))
        )

    def test_misshaped_vec3_dataset_still_yields_no_data(self):
        """A vec3 field is not width-checked: a mis-shaped dataset of its name means no data."""
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                self._read(tmp, vec3_data=np.ones((self.ngal, 2), dtype=np.float32))


class _EngineParams:
    """The slice of the engine's parameter object the snapshot and evolution stages use."""

    def __init__(self, values):
        self.params = dict(values)

    def __getitem__(self, key):
        return self.params[key]

    def get(self, key, default=None):
        return self.params.get(key, default)


def _load_engine():
    """Import mimic-plot.py afresh, whose filename is not importable by name."""
    spec = importlib.util.spec_from_file_location(
        "mimic_plot_sage_native", Path(MIMIC_PLOT_DIR) / "mimic-plot.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _engine_args(**overrides):
    values = dict(
        quiet=False,
        verbose=False,
        all_snapshots=False,
        snapshot=63,
        first_file=None,
        last_file=None,
        param_file="stub.yaml",
        evolution_plots=True,
        format=".png",
    )
    values.update(overrides)
    return SimpleNamespace(**values)


@unittest.skipUnless(HAVE_H5PY, "h5py not installed")
class TestSageWidthRefusalIsReported(unittest.TestCase):
    """The engine reports a width refusal and exits 1 rather than skipping the plots."""

    snapshot = 63
    ngal = 4

    def _write_run(self, tmp, width):
        """Write a schema with a History field of ARRAY_LENGTH and one file holding `width`."""
        _write_output_schema(tmp, extra_fields=ARRAY_SCHEMA_FIELDS)
        with h5py.File(os.path.join(tmp, "model_0.hdf5"), "w") as f:
            group = f.create_group(f"Snap_{self.snapshot}")
            _populate_snap_group(group, n=self.ngal, snap=self.snapshot, fnr=0)
            group.create_dataset(ARRAY_FIELD, data=np.ones((self.ngal, width), dtype=np.float32))
        params = _build_params(tmp)
        params.update({"OutputDir": tmp, "LastFile": 0})
        return _EngineParams(params)

    def _stub_engine(self):
        engine = _load_engine()
        engine.SNAPSHOT_PLOTS = ["stub"]
        engine.EVOLUTION_PLOTS = ["stub"]
        engine.PLOT_REQUIREMENTS = {}
        engine.EVOLUTION_PLOT_FIELDS = {}
        engine.get_available_plot_modules = lambda *_args: {
            "stub": lambda **_kwargs: ("stub.png", None)
        }
        return engine

    def _run_stage(self, stage, params, tmp):
        """Run `stage`, returning (exit code or None, its output)."""
        out = io.StringIO()
        code = None
        with contextlib.redirect_stdout(out):
            try:
                stage(params, _engine_args(), tmp, None)
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue()

    def _assert_refusal_reported(self, code, text, width):
        self.assertEqual(code, 1, text)
        self.assertIn("ERROR:", text)
        self.assertIn(f"'{ARRAY_FIELD}'", text)
        self.assertIn(f"width {width}", text)
        self.assertIn(f"width {ARRAY_LENGTH}", text)
        self.assertNotIn("no data available", text)

    def test_snapshot_stage_reports_the_refusal_and_exits(self):
        with tempfile.TemporaryDirectory() as tmp:
            width = ARRAY_LENGTH - 1
            engine = self._stub_engine()
            code, text = self._run_stage(
                engine.generate_snapshot_plots, self._write_run(tmp, width), tmp
            )
            self._assert_refusal_reported(code, text, width)

    def test_evolution_stage_reports_the_refusal_and_exits(self):
        with tempfile.TemporaryDirectory() as tmp:
            width = ARRAY_LENGTH + 1
            engine = self._stub_engine()
            code, text = self._run_stage(
                engine.generate_evolution_plots, self._write_run(tmp, width), tmp
            )
            self._assert_refusal_reported(code, text, width)

    def test_matching_width_is_not_refused(self):
        """Positive control: the same run with the schema's width plots without exiting."""
        with tempfile.TemporaryDirectory() as tmp:
            engine = self._stub_engine()
            code, text = self._run_stage(
                engine.generate_snapshot_plots, self._write_run(tmp, ARRAY_LENGTH), tmp
            )
            self.assertIsNone(code, text)
            self.assertNotIn("ERROR:", text)
            self.assertIn("Created stub plot", text)


def test_rename_vector_sfr_snapnum_and_defaults():
    """Run the per-rank field mapping and default-value test."""
    _require_h5py()
    TestSagePerRankRead(
        "test_rename_vector_sfr_snapnum_and_defaults"
    ).test_rename_vector_sfr_snapnum_and_defaults()


def test_partial_read_volume_fraction():
    """Run the per-rank partial-volume test."""
    _require_h5py()
    TestSagePerRankRead("test_partial_read_volume_fraction").test_partial_read_volume_fraction()


def test_master_file_with_core_subgroups():
    """Run the SAGE master-file layout test."""
    _require_h5py()
    TestSageMasterFileRead(
        "test_master_file_with_core_subgroups"
    ).test_master_file_with_core_subgroups()


def test_array_matching_width_is_read():
    """Run the per-snapshot array matching-width test."""
    _require_h5py()
    TestSageArrayWidth("test_matching_width_is_read").test_matching_width_is_read()


def test_array_other_width_is_refused():
    """Run the per-snapshot array width-refusal test."""
    _require_h5py()
    TestSageArrayWidth(
        "test_other_width_is_refused_naming_field_and_widths"
    ).test_other_width_is_refused_naming_field_and_widths()


def test_array_one_dimensional_dataset_is_refused():
    """Run the per-snapshot array one-dimensional refusal test."""
    _require_h5py()
    TestSageArrayWidth(
        "test_one_dimensional_dataset_is_refused"
    ).test_one_dimensional_dataset_is_refused()


def test_array_of_length_three_is_checked():
    """Run the length-3 per-snapshot array test."""
    _require_h5py()
    TestSageArrayWidth("test_length_three_array_is_checked").test_length_three_array_is_checked()


def test_array_master_file_refusal_reaches_caller():
    """Run the master-file width-refusal test."""
    _require_h5py()
    TestSageArrayWidth(
        "test_master_file_refusal_reaches_caller"
    ).test_master_file_refusal_reaches_caller()


def test_array_refusal_is_not_a_reader_error():
    """Run the refusal exception-type test."""
    _require_h5py()
    TestSageArrayWidth("test_refusal_is_not_a_reader_error").test_refusal_is_not_a_reader_error()


def test_misshaped_vec3_dataset_still_yields_no_data():
    """Run the vec3 mis-shaped dataset test."""
    _require_h5py()
    TestSageArrayWidth(
        "test_misshaped_vec3_dataset_still_yields_no_data"
    ).test_misshaped_vec3_dataset_still_yields_no_data()


def test_snapshot_stage_reports_width_refusal():
    """Run the snapshot stage's width-refusal reporting test."""
    _require_h5py()
    TestSageWidthRefusalIsReported(
        "test_snapshot_stage_reports_the_refusal_and_exits"
    ).test_snapshot_stage_reports_the_refusal_and_exits()


def test_evolution_stage_reports_width_refusal():
    """Run the evolution stage's width-refusal reporting test."""
    _require_h5py()
    TestSageWidthRefusalIsReported(
        "test_evolution_stage_reports_the_refusal_and_exits"
    ).test_evolution_stage_reports_the_refusal_and_exits()


def test_matching_width_stage_is_not_refused():
    """Run the matching-width positive control for the stage reporting tests."""
    _require_h5py()
    TestSageWidthRefusalIsReported(
        "test_matching_width_is_not_refused"
    ).test_matching_width_is_not_refused()


def main():
    """Run this file's tests via the shared framework runner."""
    return run_test_suite(
        [
            test_rename_vector_sfr_snapnum_and_defaults,
            test_partial_read_volume_fraction,
            test_master_file_with_core_subgroups,
            test_array_matching_width_is_read,
            test_array_other_width_is_refused,
            test_array_one_dimensional_dataset_is_refused,
            test_array_of_length_three_is_checked,
            test_array_master_file_refusal_reaches_caller,
            test_array_refusal_is_not_a_reader_error,
            test_misshaped_vec3_dataset_still_yields_no_data,
            test_snapshot_stage_reports_width_refusal,
            test_evolution_stage_reports_width_refusal,
            test_matching_width_stage_is_not_refused,
        ],
        "SAGE Native HDF5 Reader (test_sage_native_hdf5.py)",
    )


if __name__ == "__main__":
    sys.exit(main())
