"""Reducing a synthetic run to a calibration spec's statistics, and the reducer-set identity.

A fixture repository (the one ``test_calibration_spec`` builds, plus Mimic's two plotting helpers
copied in) holds a spec with every statistic kind: a mass function with converted edges, one
without, a binned median and two densities. A synthetic HDF5 output in Mimic's layout
(:func:`common.write_synthetic_output`) is reduced and compared value by value with expectations
worked out here: the sub-volume of 4 of 8 files, the h^3 that makes it h-free, the converted
edges, and the h conversion of masses written in ``1e10 Msun/h``. The known-bad outputs (a
missing snapshot, a missing field, an unsupported unit label, a run whose h, box or files differ
from the spec's) are each refused. The identity is shown to follow the model-side definition and
the reducer-set code version, and not the observation side or the bytes of a hashed file.
"""

import contextlib
import copy
import io
import json
import math
import os
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

import h5py
import numpy as np
import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import (  # noqa: E402
    BENCH_DIR,
    REPO_ROOT,
    assert_approx,
    tmp_path,
    write_synthetic_output,
)
from mimic_bench.calibration_spec import load_calibration_spec  # noqa: E402
from mimic_bench.code_versions import CODE_VERSIONS, REDUCER_SET, code_digests  # noqa: E402
from mimic_bench.reducers import ReductionError  # noqa: E402
from mimic_bench.reduction import (  # noqa: E402
    RunInfo,
    read_run_info,
    reduce_run,
    reducer_set_definition,
    reducer_set_identity,
    reduction_json,
)
from mimic_bench.statistics import (  # noqa: E402
    HELPER_DIRECTORY,
    HELPER_MODULES,
    load_mimic_helpers,
)
from test_calibration_spec import good_spec, none_conversion, write_fixture_repository  # noqa: E402

H = 0.73
"""The fixture simulation's hubble_h."""

LOG10_H = math.log10(H)
"""log10(0.73) = -0.1366771398795441."""

SHIFT = -2 * LOG10_H - 0.26
"""The fixture mass function's x conversion (h_power -2, table_h 1, IMF -0.26 dex):
-2 x log10(0.73) - 0.26 = 0.2733542797590882 - 0.26 = +0.0133542797590882 dex."""

VOLUME_H = 62.5**3 * 4 / 8
"""Files 0-3 of 8 of a 62.5 Mpc/h box: 244140.625 x 4 / 8 = 122070.3125 (Mpc/h)^3."""

VOLUME_PHYS = VOLUME_H / 0.389017
"""The same volume h-free: over 0.73^3 = 0.389017, in comoving Mpc^3."""

UNITS = {
    "Type": "none",
    "MassField": "1e10 Msun/h",
    "XField": "1e10 Msun/h",
    "YField": "1e10 Msun",
    "RateField": "Msun/yr",
}
"""The synthetic schema's unit labels: masses with and without h, and a rate."""

RUN = {
    "ModelName": "fixmodel",
    "SimulationName": "fixsim",
    "FirstFile": np.int32(0),
    "LastFile": np.int32(3),
    "BoxSize": 62.5,
    "Hubble_h": H,
}
"""The synthetic run's RunProperties, agreeing with the fixture spec."""

DTYPE = [
    ("Type", "i4"),
    ("MassField", "f4"),
    ("XField", "f4"),
    ("YField", "f4"),
    ("RateField", "f4"),
]
"""The synthetic galaxies' fields, single precision as Mimic writes masses."""

# Snapshot 4: per galaxy, its type, log10 h-free Msun of MassField, XField and YField (None for
# a zero), and RateField in Msun/yr.
SNAP4 = [
    (0, 9.05, 9.2, 6.0, 1.0),
    (1, 9.105, 9.5, 6.5, 2.0),
    (2, 9.15, 9.7, 7.0, 0.0),
    (0, 9.25, 9.4, None, 3.0),
    (0, None, None, 7.0, 0.5),
    (1, 8.5, 10.5, 7.5, 0.5),
]
SNAP3 = [(0, None, None, None, 4.0), (1, None, None, None, 0.0)]
SNAP2 = [
    (0, 10.0, None, None, 0.25),
    (1, 10.1, None, None, 0.25),
    (2, 10.2, None, None, 0.5),
    (0, 10.3, None, None, 1.0),
]


def _mass(log_msun, with_h):
    """A stored mass for log10 h-free Msun: in 1e10 Msun/h (x h) or in 1e10 Msun."""
    if log_msun is None:
        return 0.0
    return 10 ** (log_msun - 10) * (H if with_h else 1.0)


def galaxies(rows, fields=DTYPE):
    """A structured array of galaxies from rows of (type, log M, log x, log y, rate)."""
    data = np.zeros(len(rows), dtype=DTYPE)
    for i, (kind, mass, x, y, rate) in enumerate(rows):
        data[i] = (kind, _mass(mass, True), _mass(x, True), _mass(y, False), rate)
    names = [name for name, _ in fields]
    out = np.zeros(len(rows), dtype=fields)
    for name in names:
        out[name] = data[name]
    return out


def extra_density_statistic():
    """A density of a mass property, so the h conversion of masses enters a density too."""
    return {
        "name": "mdens",
        "kind": "density",
        "property": "MassField",
        "snapshots": [4],
        "target": {
            "table": "fixdensity",
            "y": "log10_sfrd",
            "comparison_window": [0.0, 2.0],
            "matches": [{"snapshot": 4, "rows": [0], "window": [0.0, 0.08]}],
            "conversion": {"y": none_conversion("h power not stated", "log10")},
        },
    }


def fixture_spec_raw():
    """The fixture spec: test_calibration_spec's known-good spec plus a mass density."""
    raw = good_spec()
    raw["statistics"].append(extra_density_statistic())
    return raw


def write_fixture_root(root: Path) -> None:
    """The fixture repository, with Mimic's plotting helpers copied in."""
    write_fixture_repository(root)
    for name in HELPER_MODULES:
        relative = HELPER_DIRECTORY / f"{name}.py"
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO_ROOT / relative, root / relative)


class ReductionCase(unittest.TestCase):
    """A fixture repository, its spec and a writer of synthetic outputs."""

    def setUp(self):
        self.root = tmp_path(self)
        write_fixture_root(self.root)
        self.spec = self.load(fixture_spec_raw())

    def load(self, raw):
        """Load a spec mapping against the fixture repository."""
        path = tmp_path(self) / "spec.yaml"
        path.write_text(yaml.safe_dump(raw, sort_keys=False))
        return load_calibration_spec(path, self.root)

    def write_output(self, *, units=UNITS, run=RUN, snapshots=None, fields=DTYPE):
        """Write a synthetic output; return its directory and RunInfo."""
        output = tmp_path(self) / "output"
        if snapshots is None:
            snapshots = {4: SNAP4, 3: SNAP3, 2: SNAP2}
        arrays = {snap: galaxies(rows, fields) for snap, rows in snapshots.items()}
        master = write_synthetic_output(output, arrays, units, run)
        return output, read_run_info(master)

    def assert_refused(self, output, run_info, *fragments):
        """Assert the reduction is refused and the message holds each fragment."""
        with contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(ReductionError) as caught:
                reduce_run(self.spec, output, run_info)
        for fragment in fragments:
            self.assertIn(fragment, str(caught.exception))


class TestReduceRun(ReductionCase):
    """The synthetic run reduced to every statistic kind, value by value."""

    def setUp(self):
        super().setUp()
        self.output, self.run_info = self.write_output()
        self.result = reduce_run(self.spec, self.output, self.run_info)
        self.stats = self.result.statistics

    def test_run_info_is_read_from_run_properties_and_snapshot_groups(self):
        """h, box, files from RunProperties; the snapshots from the master's SnapNNN groups."""
        self.assertEqual(self.run_info, RunInfo("model.hdf5", H, 62.5, 0, 3, (2, 3, 4)))

    def test_statistics_are_in_spec_order(self):
        """One result per statistic, keyed by name, in spec order."""
        self.assertEqual(list(self.stats), ["mf", "multi", "median", "dens", "mdens"])

    def test_mass_function_with_converted_edges_and_sub_volume(self):
        """Converted edges, counts of every type, phi over the h-free sub-volume."""
        mf = self.stats["mf"]
        # Table edges 9.0 .. 9.3 plus the conversion's +0.0133542797590882 dex.
        assert_approx(mf["edges"], [9.0 + SHIFT, 9.1 + SHIFT, 9.2 + SHIFT, 9.3 + SHIFT])
        # 9.05 and 9.105 in [9.0134, 9.1134); 9.15 in [9.1134, 9.2134); 9.25 in [9.2134, 9.3134];
        # 8.5 below; one zero. Types 1 and 2 count: centrals alone would give [1, 0, 1].
        self.assertEqual(mf["counts"].tolist(), [2, 1, 1])
        self.assertNotEqual(mf["counts"].tolist(), [1, 0, 1])
        self.assertEqual((mf["n_zero"], mf["n_galaxies"]), (1, 6))
        # phi = count / (V_phys x 0.1 dex), V_phys = 122070.3125 / 0.389017 Mpc^3.
        assert_approx(mf["phi"], np.array([2, 1, 1]) / (VOLUME_PHYS * 0.1))
        self.assertEqual(mf["unit_label"], "1e10 Msun/h")
        self.assertEqual(
            mf["units"],
            {"edges": "log10(Msun)", "phi": "Mpc^-3 dex^-1 (comoving, h-free)"},
        )

    def test_mass_function_known_bad_slips_differ(self):
        """The whole box, the h-unit volume and the unconverted edges each give other values."""
        mf = self.stats["mf"]
        whole_box = np.array([2, 1, 1]) / (62.5**3 / 0.389017 * 0.1)
        h_units = np.array([2, 1, 1]) / (VOLUME_H * 0.1)
        # 2 of 8 files is log10(2) = 0.30103 dex; forgetting h^3 is 3 log10(0.73) = -0.41003 dex.
        assert_approx(np.log10(mf["phi"] / whole_box), math.log10(2), abs_tol=1e-9)
        assert_approx(np.log10(mf["phi"] / h_units), 3 * LOG10_H, abs_tol=1e-9)
        # Unconverted edges 9.0, 9.1, 9.2, 9.3 would put 9.105 in bin 1: counts [1, 2, 1].
        self.assertNotEqual(mf["counts"].tolist(), [1, 2, 1])

    def test_mass_function_without_conversion_keeps_table_edges(self):
        """A none conversion bins on the declared edges; widths 0.098, 0.0985, 0.099 dex."""
        multi = self.stats["multi"]
        assert_approx(multi["edges"], [9.951, 10.049, 10.1475, 10.2465])
        # 10.0, 10.1 and 10.2 one per bin; 10.3 above the last edge.
        self.assertEqual(multi["counts"].tolist(), [1, 1, 1])
        assert_approx(multi["phi"], 1 / (VOLUME_PHYS * np.array([0.098, 0.0985, 0.099])))
        self.assertEqual((multi["snapshot"], multi["n_zero"]), (2, 0))

    def test_binned_median_with_its_drops(self):
        """Bin [9, 10): median of y 6.0, 6.5, 7.0 = 6.5; bin [10, 11]: one galaxy, NaN."""
        median = self.stats["median"]
        self.assertEqual(median["count"].tolist(), [3, 1])
        assert_approx(median["median"][0], 6.5)
        self.assertTrue(math.isnan(median["median"][1]))
        # x 9.4 with y zero is dropped in bin 0; the galaxy with x zero is dropped with no bin.
        self.assertEqual(median["dropped"].tolist(), [1, 0])
        self.assertEqual(median["dropped_no_x"], 1)
        # YField is in 1e10 Msun (no h); converting it with h would shift the median by 0.137.
        self.assertEqual(median["unit_labels"], {"x": "1e10 Msun/h", "y": "1e10 Msun"})
        self.assertEqual(
            median["units"],
            {
                "edges": "log10(Msun)",
                "median": "log10(Msun)",
                "p16": "log10(Msun)",
                "p84": "log10(Msun)",
            },
        )

    def test_binned_median_percentiles(self):
        """Bin [9, 10): y 6.0, 6.5, 7.0 (the median's own set: x 9.4's zero y is not in it), so
        numpy's linear 16th and 84th percentiles are 6.0 + 0.32 x 0.5 = 6.16 and 6.5 + 0.68 x 0.5
        = 6.84; bin [10, 11] holds one galaxy, below min_count 2, so both are NaN. The values pass
        through float32 storage, hence the 1e-5 tolerance."""
        median = self.stats["median"]
        assert_approx(median["p16"][0], 6.16, rel_tol=1e-5)
        assert_approx(median["p84"][0], 6.84, rel_tol=1e-5)
        self.assertTrue(math.isnan(median["p16"][1]))
        self.assertTrue(math.isnan(median["p84"][1]))

    def test_rate_density_per_snapshot(self):
        """Sums 7, 4 and 2 Msun/yr over V_phys, in spec snapshot order 4, 3, 2."""
        dens = self.stats["dens"]
        self.assertEqual(dens["snapshots"], [4, 3, 2])
        assert_approx(dens["density"], np.array([7.0, 4.0, 2.0]) / VOLUME_PHYS)
        self.assertEqual(dens["n_galaxies"].tolist(), [6, 2, 4])
        self.assertEqual(
            dens["units"],
            {
                "density": "Msun yr^-1 Mpc^-3 (comoving, h-free)",
                "sum": "Msun/yr",
                "sum_sq": "(Msun/yr)^2",
            },
        )
        # The wrong snapshot's catalogue (3 for 4) gives 4 / V_phys, not 7 / V_phys.
        self.assertNotAlmostEqual(dens["density"][0], 4.0 / VOLUME_PHYS)

    def test_rate_density_raw_sums(self):
        """The raw h-free sums beside the density, free of the volume: snapshot 4 sums 1 + 2 + 0
        + 3 + 0.5 + 0.5 = 7 with squares 1 + 4 + 0 + 9 + 0.25 + 0.25 = 14.5; snapshot 3 sums 4 + 0
        = 4 with squares 16; snapshot 2 sums 0.25 + 0.25 + 0.5 + 1 = 2 with squares 0.0625 +
        0.0625 + 0.25 + 1 = 1.375 (each exact in float32). Known-bad: dividing by the volume, as
        the density does, would give 7 / V_phys instead of 7."""
        dens = self.stats["dens"]
        self.assertEqual(dens["sum"].tolist(), [7.0, 4.0, 2.0])
        self.assertEqual(dens["sum_sq"].tolist(), [14.5, 16.0, 1.375])
        self.assertNotAlmostEqual(dens["sum"][0], 7.0 / VOLUME_PHYS)

    def test_mass_density_converts_h(self):
        """Every galaxy's MassField, 1e10 Msun/h times 1e10 / 0.73, summed with its zero."""
        expected = sum(10**m for m in (9.05, 9.105, 9.15, 9.25, 8.5)) / VOLUME_PHYS
        assert_approx(self.stats["mdens"]["density"], [expected])
        self.assertEqual(
            self.stats["mdens"]["units"],
            {"density": "Msun Mpc^-3 (comoving, h-free)", "sum": "Msun", "sum_sq": "(Msun)^2"},
        )
        # The raw sums in h-free Msun: the same masses, not divided by the volume, and squared.
        masses = [10**m for m in (9.05, 9.105, 9.15, 9.25, 8.5)]
        assert_approx(self.stats["mdens"]["sum"], [sum(masses)])
        assert_approx(self.stats["mdens"]["sum_sq"], [sum(m * m for m in masses)])

    def test_stored_edges_and_volume_are_the_identity_definition(self):
        """The edges binned and the volume divided by are those the identity records."""
        definition = self.result.definition
        self.assertEqual(definition, reducer_set_definition(self.spec))
        assert_approx(definition["volume"]["value"], VOLUME_PHYS)
        self.assertEqual(
            {
                k: definition["volume"][k]
                for k in ("box_size", "hubble_h", "n_files", "total_files")
            },
            {"box_size": 62.5, "hubble_h": H, "n_files": 4, "total_files": 8},
        )
        for entry in definition["statistics"]:
            if entry["edges"] is not None:
                self.assertEqual(self.stats[entry["name"]]["edges"].tolist(), entry["edges"])

    def test_identity_is_known_before_the_run(self):
        """The identity from the spec and code alone equals the one the reduction records."""
        helpers = load_mimic_helpers(self.root)
        self.assertEqual(self.result.identity, reducer_set_identity(self.spec, helpers))
        self.assertEqual(self.result.code, code_digests(REDUCER_SET))

    def test_json_writes_nan_as_null(self):
        """The empty median bin is written as null, and no NaN token appears."""
        text = reduction_json(self.result)
        self.assertNotIn("NaN", text)
        document = json.loads(text)
        self.assertIsNone(document["statistics"]["median"]["median"][1])
        self.assertEqual(document["statistics"]["mf"]["counts"], [2, 1, 1])
        self.assertEqual(document["identity"], self.result.identity)

    def test_float32_hubble_h_is_accepted(self):
        """An h stored as a float32 round trip of 0.73 is within the relative 1e-6."""
        output, run_info = self.write_output(run={**RUN, "Hubble_h": np.float32(H)})
        self.assertNotEqual(run_info.hubble_h, H)
        reduce_run(self.spec, output, run_info)


class TestRefusedOutputs(ReductionCase):
    """Each known-bad output is refused."""

    def test_missing_snapshot(self):
        """A run that did not write snapshot 3 is refused, naming it."""
        output, run_info = self.write_output(snapshots={4: SNAP4, 2: SNAP2})
        self.assert_refused(output, run_info, "not 3")

    def test_snapshot_group_missing_from_the_file(self):
        """A snapshot the run info lists but the master lacks is refused."""
        output, run_info = self.write_output(snapshots={4: SNAP4, 2: SNAP2})
        claimed = RunInfo(run_info.master_name, H, 62.5, 0, 3, (2, 3, 4))
        self.assert_refused(output, claimed, "snapshot 3 could not be read")

    def test_missing_field(self):
        """A run without the density's RateField is refused, naming it."""
        fields = [field for field in DTYPE if field[0] != "RateField"]
        output, run_info = self.write_output(fields=fields)
        self.assert_refused(output, run_info, "RateField")

    def test_unsupported_unit_label(self):
        """A unit label neither a mass label nor Msun/yr is refused, naming it."""
        output, run_info = self.write_output(units={**UNITS, "RateField": "Msun/Gyr"})
        self.assert_refused(output, run_info, "'dens'", "Msun/Gyr")

    def test_run_hubble_h_differs_from_the_spec(self):
        """A run at h = 0.7 is refused against a spec whose simulation has 0.73."""
        output, run_info = self.write_output(run={**RUN, "Hubble_h": 0.7})
        self.assert_refused(output, run_info, "Hubble_h", "0.7")

    def test_run_box_size_or_files_differ_from_the_spec(self):
        """A different box size, first file or last file is refused."""
        for key, value in (("BoxSize", 500.0), ("FirstFile", 1), ("LastFile", 7)):
            with self.subTest(key=key):
                output, run_info = self.write_output(run={**RUN, key: value})
                self.assert_refused(output, run_info, key)

    def test_negative_value(self):
        """A negative mass in the catalogue is refused, naming the statistic."""
        rows = [(0, 9.05, 9.2, 6.0, 1.0)]
        output, run_info = self.write_output(snapshots={4: rows, 3: SNAP3, 2: SNAP2})
        with h5py.File(output / "model.hdf5", "r+") as handle:
            dataset = handle["Snap004/File000/Galaxies"]
            data = dataset[:]
            data["MassField"] = -1.0
            dataset[...] = data
        self.assert_refused(output, run_info, "'mf'", "negative")


class TestIdentity(ReductionCase):
    """The identity follows the model side and the code version, never the observation side."""

    def identity(self, raw=None, root=None):
        spec = self.spec if raw is None else self.load(raw)
        return reducer_set_identity(spec, load_mimic_helpers(root or self.root))

    def test_model_side_changes_change_it(self):
        """A name, kind's edges, min_count, property, snapshot, x conversion or box changes it."""
        base = self.identity()

        def median(raw):
            return next(s for s in raw["statistics"] if s["name"] == "median")

        def mf(raw):
            return next(s for s in raw["statistics"] if s["name"] == "mf")

        def shift_imf(raw):
            mf(raw)["target"]["conversion"]["x"]["imf_shift_dex"] = -0.25
            witness = mf(raw)["target"]["witnesses"][0]
            witness["expected"] = witness["expected"] + 0.01

        changes = {
            "name": lambda raw: median(raw).update(name="median2"),
            "edges": lambda raw: median(raw)["bins"].update(edges=[9.0, 10.0, 12.0]),
            "min_count": lambda raw: median(raw).update(min_count=3),
            "property": lambda raw: median(raw).update(x_property="OtherField"),
            "snapshots": lambda raw: raw["statistics"][-1].update(
                snapshots=[3],
                target={
                    **raw["statistics"][-1]["target"],
                    "matches": [{"snapshot": 3, "rows": [1]}],
                },
            ),
            "x conversion": shift_imf,
            "box": lambda raw: raw["box"].update(last_file=5),
        }
        for label, change in changes.items():
            with self.subTest(change=label):
                raw = fixture_spec_raw()
                change(raw)
                self.assertNotEqual(self.identity(raw), base)

    def test_observation_side_changes_leave_it(self):
        """Notes, windows, a match's window and the witnesses' order leave it unchanged."""
        base = self.identity()

        def statistic(raw, name):
            return next(s for s in raw["statistics"] if s["name"] == name)

        changes = {
            "note": lambda raw: statistic(raw, "dens")["target"]["conversion"].update(
                y=none_conversion("another note", "log10")
            ),
            "window": lambda raw: statistic(raw, "median")["target"].update(
                comparison_window=[0.0, 0.2]
            ),
            "match window": lambda raw: statistic(raw, "dens")["target"]["matches"][0].update(
                window=[0.0, 0.1]
            ),
            "witness order": lambda raw: statistic(raw, "mf")["target"]["witnesses"].reverse(),
            "err table_h": lambda raw: statistic(raw, "mf")["target"]["conversion"]["err"].pop(
                "table_h"
            ),
        }
        for label, change in changes.items():
            with self.subTest(change=label):
                raw = fixture_spec_raw()
                change(raw)
                spec = self.load(raw)
                self.assertNotEqual(spec, self.spec)
                self.assertEqual(self.identity(raw), base)

    def test_code_version_bumps_change_it(self):
        """A bump of the reducer-set code version changes it, each version giving its own; an edit
        to a Mimic helper's bytes does not (the helpers are rows of the frozen code table)."""
        base = self.identity()
        seen = {base}
        live = CODE_VERSIONS[REDUCER_SET]
        for version in (live + 1, live + 2):
            with self.subTest(version=version):
                with mock.patch.dict(CODE_VERSIONS, {REDUCER_SET: version}):
                    current = self.identity()
                self.assertNotIn(current, seen)
                seen.add(current)
        self.assertEqual(self.identity(), base)
        for name in HELPER_MODULES:
            with self.subTest(file=name):
                path = self.root / HELPER_DIRECTORY / f"{name}.py"
                path.write_bytes(path.read_bytes() + b"\n# an edit\n")
                self.assertEqual(self.identity(), base)


def selected_spec_raw(name, base, select):
    """The fixture spec plus a copy of statistic ``base`` named ``name`` with ``select`` (none
    when it is None)."""
    raw = fixture_spec_raw()
    statistic = copy.deepcopy(next(s for s in raw["statistics"] if s["name"] == base))
    statistic["name"] = name
    if select is not None:
        statistic["select"] = select
    raw["statistics"].append(statistic)
    return raw


CENTRALS = [{"property": "Type", "in": [0]}]
"""A centrals-only selection: Type is labelled ``none`` and passed unconverted."""

QUIESCENT = [{"ratio": ["RateField", "MassField"], "below": 1e-9}]
"""An sSFR below 1e-9 / yr: RateField in Msun/yr over MassField converted to Msun."""

BULGE_RICH = [{"ratio": ["XField", "YField"], "above": 10**2.85}]
"""XField over YField above 10^2.85 = 707.9, both converted to Msun (one with h, one without)."""


class TestSelection(ReductionCase):
    """A selected statistic is reduced over its selected galaxies only, by the core."""

    def reduce(self, raw, edit=None, fields=DTYPE, units=UNITS):
        """Reduce the synthetic run under ``raw``, after ``edit`` changes snapshot 4's array."""
        self.spec = self.load(raw)
        arrays = {
            snap: galaxies(rows, fields) for snap, rows in ((4, SNAP4), (3, SNAP3), (2, SNAP2))
        }
        if edit is not None:
            edit(arrays[4])
        master = write_synthetic_output(tmp_path(self) / "output", arrays, units, RUN)
        return reduce_run(self.spec, master.parent, read_run_info(master))

    def test_selection_free_entries_have_no_selection_key(self):
        """The fixture spec's definition, as the reduction records it, holds no selection."""
        output, run_info = self.write_output()
        result = reduce_run(self.spec, output, run_info)
        for entry in result.definition["statistics"]:
            self.assertNotIn("selection", entry)

    def test_centrals_only_mass_function(self):
        """SNAP4's types 0, 1, 2, 0, 0, 1: the centrals are 9.05 (bin 0), 9.25 (bin 2) and the zero
        mass, so counts [1, 0, 1] with one zero of 3 galaxies, against all types' [2, 1, 1]."""
        result = self.reduce(selected_spec_raw("mf_central", "mf", CENTRALS))
        central, every = result.statistics["mf_central"], result.statistics["mf"]
        self.assertEqual(central["counts"].tolist(), [1, 0, 1])
        self.assertEqual((central["n_zero"], central["n_galaxies"]), (1, 3))
        self.assertEqual(every["counts"].tolist(), [2, 1, 1])
        self.assertEqual(
            result.definition["statistics"][-1]["selection"], [{"property": "Type", "in": [0.0]}]
        )

    def test_centrals_only_density_is_over_the_box_volume(self):
        """phi is the selected counts over the h-free sub-volume x 0.1 dex; a volume scaled by the
        selected fraction (3 of 6 galaxies) would give twice that."""
        central = self.reduce(selected_spec_raw("mf_central", "mf", CENTRALS)).statistics
        phi = central["mf_central"]["phi"]
        assert_approx(phi, np.array([1, 0, 1]) / (VOLUME_PHYS * 0.1))
        self.assertNotAlmostEqual(phi[0], 1 / (VOLUME_PHYS * 3 / 6 * 0.1))

    def test_quiescent_mass_function(self):
        """sSFR per galaxy: 1/10^9.05 = 8.9e-10, 2/10^9.105 = 1.6e-9, 0, 3/10^9.25 = 1.7e-9, a zero
        mass (fails), 0.5/10^8.5 = 1.6e-9; below 1e-9 keeps 9.05 (bin 0) and 9.15 (bin 1)."""
        stats = self.reduce(selected_spec_raw("mf_quiescent", "mf", QUIESCENT)).statistics
        quiescent = stats["mf_quiescent"]
        self.assertEqual(quiescent["counts"].tolist(), [1, 1, 0])
        self.assertEqual((quiescent["n_zero"], quiescent["n_galaxies"]), (0, 2))

    def test_binned_median_over_a_mass_ratio(self):
        """log X - log Y per galaxy: 3.2, 3.0, 2.7, a zero Y (fails, where X / 0 = inf would pass),
        a zero X (ratio 0), 3.0; above 2.85 keeps (9.2, 6.0) and (9.5, 6.5) in bin 0, median 6.25,
        and (10.5, 7.5) alone in bin 1. Unselected, bin 0 has 3 and drops the zero Y."""
        stats = self.reduce(selected_spec_raw("median_ratio", "median", BULGE_RICH)).statistics
        median = stats["median_ratio"]
        self.assertEqual(median["count"].tolist(), [2, 1])
        assert_approx(median["median"][0], 6.25, rel_tol=1e-6)
        self.assertTrue(math.isnan(median["median"][1]))
        self.assertEqual((median["dropped"].tolist(), median["dropped_no_x"]), ([0, 0], 0))
        self.assertEqual(stats["median"]["dropped"].tolist(), [1, 0])

    def test_clauses_are_anded_and_strict(self):
        """Type 0 and RateField above 0.5 keep SNAP4 rows 0 (9.05, bin 0) and 3 (9.25, bin 2) only:
        either clause alone keeps 3 galaxies, and an inclusive above admits row 4 (rate 0.5, zero
        mass). Type below 1 keeps the centrals' [1, 0, 1]; an inclusive below adds the type-1
        9.105 (bin 0)."""
        select = [*CENTRALS, {"property": "RateField", "above": 0.5}]
        stats = self.reduce(selected_spec_raw("mf_both", "mf", select)).statistics
        both = stats["mf_both"]
        self.assertEqual(both["counts"].tolist(), [1, 0, 1])
        self.assertEqual((both["n_zero"], both["n_galaxies"]), (0, 2))
        select = [{"property": "Type", "below": 1}]
        below = self.reduce(selected_spec_raw("mf_below", "mf", select)).statistics["mf_below"]
        self.assertEqual(below["counts"].tolist(), [1, 0, 1])

    def test_a_ratio_with_a_non_finite_value_or_a_negative_denominator_fails(self):
        """An infinite RateField on row 1 (9.105) would pass above 1e-9, leaving rows 3 (9.25) and
        5 (8.5, below the edges); an infinite or negative MassField on row 0 would pass below 1e-9
        (1 / inf = 0; 1 / -1.4e10 < 0), leaving row 2 (9.15, rate 0)."""

        def edited(name, row, value):
            return lambda array: array[name].__setitem__(row, value)

        cases = (
            ("RateField", 1, np.inf, "above", [0, 0, 1], 2),
            ("MassField", 0, np.inf, "below", [0, 1, 0], 1),
            ("MassField", 0, -1.0, "below", [0, 1, 0], 1),
        )
        for name, row, value, comparator, counts, n_galaxies in cases:
            with self.subTest(field=name, value=value):
                select = [{"ratio": ["RateField", "MassField"], comparator: 1e-9}]
                raw = selected_spec_raw("mf_ratio", "mf", select)
                raw["statistics"] = raw["statistics"][-1:]  # the others refuse the edited row
                result = self.reduce(raw, edited(name, row, value)).statistics["mf_ratio"]
                self.assertEqual(result["counts"].tolist(), counts)
                self.assertEqual(result["n_galaxies"], n_galaxies)

    def test_selected_fields_are_read_only(self):
        """The kind receives the 3 centrals' masses, and writing to them raises."""
        raw = selected_spec_raw("mf_central", "mf", CENTRALS)
        kind = self.load(raw).registry.statistic_kind("mass_function")
        received = []
        original = type(kind).reduce

        def spy(self_kind, definition, fields, context):
            received.append(fields)
            return original(self_kind, definition, fields, context)

        with mock.patch.object(type(kind), "reduce", spy):
            self.reduce(raw)
        values = received[-1][4]["MassField"].values  # mf_central, the last mass function
        self.assertEqual(len(values), 3)
        with self.assertRaises(ValueError):
            values[0] = 1.0

    def test_integers_beyond_2_53_are_refused(self):
        """Adjacent IDs 9007200000000000 and ...001 are one float64; selecting on them is refused,
        naming the property."""

        def ids(array):
            array["Type"][:2] = [9007200000000000, 9007200000000001]

        fields = [("Type", "i8"), *DTYPE[1:]]
        raw = selected_spec_raw("mf_id", "mf", [{"property": "Type", "in": [9007200000000000]}])
        with self.assertRaises(ReductionError) as caught:
            self.reduce(raw, ids, fields, {**UNITS, "Type": "dimensionless"})
        self.assertIn("'mf_id'", str(caught.exception))
        self.assertIn("Type", str(caught.exception))

    def test_identity_follows_the_canonical_selection(self):
        """Selected differs from unselected and from another threshold; in order is canonical."""

        def identity(select):
            spec = self.load(selected_spec_raw("s", "mf", select))
            return reducer_set_identity(spec, load_mimic_helpers(self.root))

        self.assertNotEqual(identity(CENTRALS), identity(None))
        self.assertNotEqual(identity(QUIESCENT), identity([{**QUIESCENT[0], "below": 2e-9}]))
        self.assertEqual(
            identity([{"property": "Type", "in": [0, 1]}]),
            identity([{"property": "Type", "in": [1, 0]}]),
        )

    def test_selection_property_with_an_unsupported_label_is_refused(self):
        """A selection property labelled Mpc/h is refused, naming the property and the label."""
        self.spec = self.load(selected_spec_raw("mf_central", "mf", CENTRALS))
        output, run_info = self.write_output(units={**UNITS, "Type": "Mpc/h"})
        self.assert_refused(output, run_info, "'mf_central'", "Type", "'Mpc/h'")


class TestRealSpec(unittest.TestCase):
    """The shipped sage16 spec's reducer set, in model units."""

    def test_definition_of_the_shipped_spec(self):
        """Volume 1,953,125 (Mpc/h)^3 over 0.73^3; only the converted mass function moves."""
        spec = load_calibration_spec(BENCH_DIR / "specs" / "sage16-calibration.yaml", REPO_ROOT)
        definition = reducer_set_definition(spec)
        # 500^3 x 8 / 512 = 1,953,125 (Mpc/h)^3; over 0.389017 = 5,020,668.0... Mpc^3.
        assert_approx(definition["volume"]["value"], 1953125 / 0.389017)
        edges = {entry["name"]: entry["edges"] for entry in definition["statistics"]}
        # The first statistic's edges 7.0 .. 12.0 shift by -2 log10(0.73) - 0.26 dex.
        assert_approx(edges["smf_z0"][0], 7.0 + SHIFT)
        assert_approx(edges["smf_z0"][-1], 12.0 + SHIFT)
        # A none conversion leaves the declared edges.
        self.assertEqual(edges["bhbm_z0"][0], 9.0)
        self.assertIsNone(edges["sfrd"])
        identity = reducer_set_identity(spec, load_mimic_helpers(REPO_ROOT))
        self.assertEqual(len(identity), 64)


if __name__ == "__main__":
    unittest.main()
