"""Training data from a run store written by hand: every column's value and noise variance, the
variance floor, support screening, run identities and exclusions, and the training identity.

The fixture is ``test_target_kinds``' repository (every built-in statistic kind, and the outside
kind ``fraction_above`` with its two extension files) and a store written here
(:func:`common.write_store_design`, :func:`common.write_store_run`) for design sets ``a`` (4 rows)
and ``b`` (2 rows):

* run ``K0`` lists rows a-0000 and a-0001 (a run key shared by two design rows), verified;
* run ``K1`` lists a-0002, verified;
* run ``K2`` lists a-0003, its latest attempt ``unverified`` (excluded);
* run ``K3`` lists b-0000, verified but reduced only under another reducer set (excluded, never
  mixed in);
* b-0001 has no run (excluded).

The stored values (:func:`stored_k0`, :func:`stored_k1`) are chosen so that each kind's columns
can be worked out by hand: ``LOG10E^2`` = log10(e)^2 = 0.4342944819032518^2 = 0.18861169701161387.
"""

import json
import math
import os
import shutil
import sys
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.training as training  # noqa: E402
from common import (  # noqa: E402
    MALFORMED_ATTEMPTS,
    REPO_ROOT,
    assert_approx,
    malform_record,
    write_proposed_design,
    write_store_design,
    write_store_run,
)
from mimic_bench.calibration_spec import load_calibration_spec  # noqa: E402
from mimic_bench.code_versions import (  # noqa: E402
    CODE_VERSIONS,
    REDUCER_SET,
    TRAINING,
    VERSION_KEY,
    code_digests,
)
from mimic_bench.component_contracts import canonical_json, target_columns  # noqa: E402
from mimic_bench.design import SobolDesignError  # noqa: E402
from mimic_bench.extensions import ExtensionError  # noqa: E402
from mimic_bench.provenance import sha256_bytes  # noqa: E402
from mimic_bench.reduction import reducer_set_identity  # noqa: E402
from mimic_bench.runfile import parse_template  # noqa: E402
from mimic_bench.statistic_columns import LOG10E, MEDIAN_EFFICIENCY  # noqa: E402
from mimic_bench.statistics import load_mimic_helpers  # noqa: E402
from mimic_bench.store import MALFORMED_RECORD, plan_runs
from mimic_bench.store_designs import stored_design
from mimic_bench.store_inputs import run_time_inputs
from mimic_bench.training import (  # noqa: E402
    NO_REDUCTION,
    NO_RUN,
    VARIANCE_FLOOR,
    TrainingError,
    TrainingOptions,
    TrainingRun,
    column_id,
    input_names,
    statistic_columns_of,
    training_data,
    training_identity,
)
from test_extensions import FRACTION_FILE, fraction_statistic  # noqa: E402
from test_reduction import fixture_spec_raw  # noqa: E402
from test_target_kinds import (  # noqa: E402
    ASSUMED,
    COLUMNS_FILE,
    TargetCase,
    analytic_spec_raw,
    fit_raw,
    fit_statistic,
)

LOG10E2 = LOG10E**2
"""log10(e)^2 = 0.18861169701161387."""

K0, K1, K2, K3 = (f"{n:064x}" for n in (0xA0, 0xA1, 0xA2, 0xA3))
"""The fixture's run keys."""

K4 = f"{0xA4:064x}"
"""The run of row a-0003 in the four-run store (:meth:`StoreCase.write_four_runs`)."""

VOLUME = 1.0e6
"""The volume the floored-training store records for ``mf`` (:meth:`StoreCase.write_floor_runs`;
none for ``multi``)."""

OTHER_IDENTITY = "f" * 64
"""A reducer-set identity that is not the spec's."""


def stored_k0() -> dict:
    """Run K0's stored statistics, as the store holds them (NaN as None)."""
    return {
        # Counts 4, 0, 1 in [9, 9.1), [9.1, 9.2), [9.2, 9.3].
        "mf": {"counts": [4, 0, 1], "phi": [4e-3, 0.0, 1e-3]},
        "multi": {"counts": [1, 1, 1], "phi": [1e-4, 2e-4, 3e-4]},
        # min_count 2: bin [10, 11] holds one galaxy, so its median and percentiles are null.
        "median": {
            "median": [6.5, None],
            "p16": [6.16, None],
            "p84": [6.84, None],
            "count": [3, 1],
        },
        # Snapshot 2's sum is zero: no value.
        "dens": {"density": [0.7, 0.4, 0.0], "sum": [7.0, 4.0, 0.0], "sum_sq": [14.5, 16.0, 0.0]},
        "mdens": {"density": [2.0], "sum": [20.0], "sum_sq": [200.0]},
        # 3 of 10 above at snapshot 4, none of 4 at snapshot 3.
        "frac": {"n": [10, 4], "above": [3, 0]},
    }


def stored_k1() -> dict:
    """Run K1's stored statistics: other values, the same empty and constant bins."""
    return {
        "mf": {"counts": [2, 0, 1], "phi": [2e-3, 0.0, 1e-3]},
        "multi": {"counts": [2, 2, 2], "phi": [2e-4, 4e-4, 6e-4]},
        # A bin whose 16th and 84th percentiles coincide: a zero variance, floored.
        "median": {"median": [7.0, None], "p16": [7.0, None], "p84": [7.0, None], "count": [2, 1]},
        "dens": {"density": [0.5, 0.1, 0.3], "sum": [5.0, 1.0, 3.0], "sum_sq": [9.0, 1.0, 5.0]},
        "mdens": {"density": [4.0], "sum": [40.0], "sum_sq": [400.0]},
        # 5 of 10, and every one of 4.
        "frac": {"n": [10, 4], "above": [5, 4]},
    }


class StoreCase(TargetCase):
    """test_target_kinds' repository and the hand-written store of the module docstring."""

    def setUp(self):
        super().setUp()
        self.spec_path = self.write(analytic_spec_raw(), "spec.yaml")
        self.spec = load_calibration_spec(self.spec_path, self.root)
        self.store = self.spec.store
        self.identity = reducer_set_identity(self.spec, load_mimic_helpers(self.root))
        self.rows = {name: write_store_design(self.store, self.spec, name) for name in "ab"}
        self.write_runs()

    def write_runs(self, k0=None, k1=None, definition=None):
        """Write the fixture's runs, K0's and K1's statistics and reduction definition
        replaceable."""
        identity = self.identity
        write_store_run(
            self.store,
            K0,
            [("a", "a-0000"), ("a", "a-0001")],
            k0 or stored_k0(),
            identity,
            definition=definition,
        )
        write_store_run(
            self.store, K1, [("a", "a-0002")], k1 or stored_k1(), identity, definition=definition
        )
        write_store_run(
            self.store, K2, [("a", "a-0003")], stored_k1(), identity, status="unverified"
        )
        write_store_run(self.store, K3, [("b", "b-0000")], stored_k1(), OTHER_IDENTITY)

    def write_floor_runs(self):
        """The fixture's runs with stored edges, ``mf`` [9.1, 9.2) filled in K0 (two rows) and
        empty in K1 (one row), ``multi`` [10.049, 10.1475) empty in both, and a volume recorded for
        every statistic but ``multi``, as the reducer records one for each statistic."""
        k0, k1 = stored_k0(), stored_k1()
        k0["mf"] = {"counts": [4, 2, 1], "phi": [4e-3, 2e-3, 1e-3]}
        for stored in (k0, k1):
            stored["mf"]["edges"] = [9.0, 9.1, 9.2, 9.3]
            stored["multi"] = {
                "edges": [9.951, 10.049, 10.1475, 10.2465],
                "counts": [1, 0, 2],
                "phi": [1e-4, 0.0, 2e-4],
            }
        volumes = [
            {"name": statistic.name, "volume": {"value": VOLUME}}
            for statistic in self.spec.statistics
            if statistic.name != "multi"
        ]
        self.write_runs(k0, k1, {"statistics": volumes})

    def write_four_runs(self):
        """Set a's four rows each with its own verified run, mf [9, 9.1) holding 0, 3, 5 and 8
        objects; K0's other values in rows 0 and 2, K1's in rows 1 and 3."""
        for number, (key, count) in enumerate(zip((K0, K1, K2, K4), (0, 3, 5, 8), strict=True)):
            stored = stored_k0() if number % 2 == 0 else stored_k1()
            stored["mf"] = {
                "counts": [count, 1 + number, 1],
                "phi": [count * 1e-3, (1 + number) * 1e-3, 1e-3],
            }
            write_store_run(self.store, key, [("a", f"a-{number:04d}")], stored, self.identity)

    def data(self, sets=("a", "b"), **keywords):
        return training_data(self.spec, self.store, list(sets), **keywords)

    def column(self, data, statistic, label):
        """The index of ``(statistic, label)`` among the data's columns."""
        return [column_id(c) for c in data.columns].index((statistic, label))


class TestRowsAndRuns(StoreCase):
    """Which design rows become X rows, and the exclusions with their reasons."""

    def test_known_good_rows_inputs_and_shared_key(self):
        """Three rows: a-0000 and a-0001 share K0 (each its own inputs, K0's outputs), a-0002 is
        K1's. X holds the unit coordinates u_Alpha, u_Gamma (searched, metadata order),
        u_SubSteps (SubSteps varies) and u_Inert, read from the stored design."""
        data = self.data()
        self.assertEqual(data.inputs, ("u_Alpha", "u_Gamma", "u_SubSteps", "u_Inert"))
        self.assertEqual(data.inputs, input_names(self.spec))
        self.assertEqual(
            [(run.key, run.set, run.row_id) for run in data.runs],
            [(K0, "a", "a-0000"), (K0, "a", "a-0001"), (K1, "a", "a-0002")],
        )
        self.assertEqual(data.keys, (K0, K1))
        rows = self.rows["a"][:3]
        expected = [[row.value(name) for name in data.inputs] for row in rows]
        self.assertEqual(data.X.tolist(), expected)
        # The shared key's rows differ in their inert coordinate and carry the same outputs.
        self.assertNotEqual(data.X[0, 3], data.X[1, 3])
        np.testing.assert_array_equal(data.Y[0], data.Y[1])
        np.testing.assert_array_equal(data.V[0], data.V[1])

    def test_known_bad_excluded_rows_are_reported_not_mixed_in(self):
        """a-0003's run is unverified; b-0000's run is reduced only under another reducer set (a
        reducer set that differs is excluded and reported, never mixed in); b-0001 has no run."""
        data = self.data()
        self.assertEqual(
            [(e.set, e.row_id, e.keys, e.reason) for e in data.excluded],
            [
                ("a", "a-0003", (K2,), "unverified (latest attempt unverified)"),
                ("b", "b-0000", (K3,), NO_REDUCTION),
                ("b", "b-0001", (), NO_RUN),
            ],
        )
        self.assertNotIn(K3, data.keys)
        self.assertEqual(data.X.shape, (3, 4))

    def test_a_row_listed_by_two_usable_runs_is_excluded(self):
        """Two usable stored runs listing one row (two executables' runs of it) leave it out,
        naming both."""
        other = f"{0xB0:064x}"
        write_store_run(self.store, other, [("a", "a-0002")], stored_k1(), self.identity)
        data = self.data(sets=("a",))
        entry = next(e for e in data.excluded if e.row_id == "a-0002")
        self.assertEqual((entry.reason, entry.keys), (training.SEVERAL_RUNS, (K1, other)))

    def test_a_stale_unusable_record_does_not_exclude_a_good_row(self):
        """Beside K1 (usable), a stale record whose run failed, one unverified and one reduced
        only under another reducer set also list a-0002: the row trains on K1 alone."""
        for number, status, identity in (
            (0xB1, "failed", self.identity),
            (0xB2, "unverified", self.identity),
            (0xB3, "verified", OTHER_IDENTITY),
        ):
            write_store_run(
                self.store,
                f"{number:064x}",
                [("a", "a-0002")],
                stored_k0(),
                identity,
                status=status,
            )
        data = self.data(sets=("a",))
        self.assertIn(TrainingRun(K1, "a", "a-0002"), data.runs)
        self.assertNotIn("a-0002", [e.row_id for e in data.excluded])
        index = [run.row_id for run in data.runs].index("a-0002")
        assert_approx(data.Y[index, self.column(data, "frac", "snap004")], 0.5)  # K1's 5 / 10

    def test_a_row_none_of_whose_runs_is_usable_names_why(self):
        """Two unusable runs of one row: unverified when neither passed Mimic's checks (both
        statuses named), else no reduction under the identity."""
        write_store_run(
            self.store,
            f"{0xB4:064x}",
            [("a", "a-0003")],
            stored_k1(),
            self.identity,
            status="failed",
        )
        data = self.data(sets=("a",))
        entry = next(e for e in data.excluded if e.row_id == "a-0003")
        self.assertEqual(entry.reason, "unverified (latest attempt failed, unverified)")
        self.assertEqual(len(entry.keys), 2)
        write_store_run(self.store, f"{0xB5:064x}", [("a", "a-0003")], stored_k1(), OTHER_IDENTITY)
        entry = next(e for e in self.data(sets=("a",)).excluded if e.row_id == "a-0003")
        self.assertEqual(entry.reason, NO_REDUCTION)

    def test_a_reduction_failed_only_attempt_is_used(self):
        """The store's reuse rule: an attempt failed only by a reduction (under another identity)
        still passed Mimic's checks, so its reduction under the spec's identity is used."""
        write_store_run(
            self.store,
            K1,
            [("a", "a-0002")],
            stored_k1(),
            self.identity,
            status="failed",
            failed_reduction=OTHER_IDENTITY,
        )
        self.assertIn(K1, self.data().keys)

    def test_the_usable_run_rule_is_the_stores(self):
        """training's predicate agrees with the store's reuse rule (StoreCommand._run_passed) on
        every kind of latest attempt."""
        from mimic_bench.store import StoreCommand

        attempts = [
            {"status": "verified", "failed_reduction": None},
            {"status": "failed", "failed_reduction": OTHER_IDENTITY},
            {"status": "failed", "failed_reduction": None},
            {"status": "unverified", "failed_reduction": None},
            {"status": "interrupted", "failed_reduction": None},
        ]
        expected = [True, True, False, False, False]
        for attempt, passed in zip(attempts, expected, strict=True):
            record = {"attempts": [{"status": "verified"}, attempt]}
            with self.subTest(attempt=attempt):
                self.assertEqual(StoreCommand._run_passed(record), passed)
                self.assertEqual(
                    training._run_passed(self.store, K1, record), (passed, attempt["status"])
                )
        # A record that cannot be read at all: not passed, with no status (None, as before R13).
        self.assertEqual(training._run_passed(self.store, K1, None), (False, None))

    def test_known_bad_a_malformed_record_is_excluded_and_named(self):
        """R13: K1's record (verified; it lists a-0002) with its attempts in each shape no reader
        can read is a failed run, never a crash: training excludes a-0002 naming the record (the
        other rows still train), run_columns refuses it naming the record, and the record's bytes
        are unchanged. The known-good control is K1 as written, trained on."""
        self.assertIn(TrainingRun(K1, "a", "a-0002"), self.data(sets=("a",)).runs)
        path = self.store / "runs" / K1 / "record.json"
        named = f"{MALFORMED_RECORD}: {path}"
        original = path.read_bytes()
        for shape in MALFORMED_ATTEMPTS:
            with self.subTest(shape=shape):
                written = malform_record(self.store, K1, shape)
                passed, reason = training._run_passed(self.store, K1, json.loads(path.read_text()))
                self.assertFalse(passed)
                self.assertTrue(reason.startswith(named), reason)
                self.assertIn("archive", reason)
                data = self.data(sets=("a",))
                entry = next(e for e in data.excluded if e.row_id == "a-0002")
                self.assertEqual(entry.keys, (K1,))
                self.assertTrue(entry.reason.startswith(named), entry.reason)
                self.assertIn(TrainingRun(K0, "a", "a-0000"), data.runs)
                with self.assertRaisesRegex(TrainingError, f"run {K1}: {MALFORMED_RECORD}: "):
                    training.run_columns(self.spec, self.store, K1, ["frac"])
                self.assertEqual(path.read_bytes(), written)
                path.write_bytes(original)

    def test_known_bad_refused_requests(self):
        """No set, a repeated set, an unknown set, a set the store holds no design for, a stored
        design that differs from the spec's, and no usable run are each refused."""
        with self.assertRaises(TrainingError):
            self.data(sets=())
        with self.assertRaises(TrainingError):
            self.data(sets=("a", "a"))
        with self.assertRaises(SobolDesignError):
            self.data(sets=("zz",))
        with self.assertRaises(SobolDesignError):
            self.data(sets=("../a",))
        (self.store / "designs" / "b.csv").unlink()
        with self.assertRaisesRegex(TrainingError, "holds no design for set 'b'"):
            self.data(sets=("b",))
        path = self.store / "designs" / "a.csv"
        lines = path.read_text().splitlines()
        cells = lines[1].split(",")
        cells[1] = repr(float(cells[1]) / 2)  # a-0000's first unit coordinate, halved
        path.write_text("\n".join([lines[0], ",".join(cells), *lines[2:]]) + "\n")
        with self.assertRaisesRegex(TrainingError, "differs from the one the spec builds"):
            self.data(sets=("a",))

    def test_known_bad_no_usable_run_is_refused(self):
        """A set whose every row is excluded is refused, the exclusions counted."""
        write_store_design(self.store, self.spec, "b")
        with self.assertRaises(TrainingError) as caught:
            self.data(sets=("b",))
        message = str(caught.exception)
        for fragment in (
            "2 row(s) excluded",
            "no reduction under the reducer-set identity: 1",
            "no stored run lists the row: 1",
            "mimic-bench.py run --spec",
            "--retry-failed",
        ):
            self.assertIn(fragment, message)


class TestOneExecutable(StoreCase):
    """The rows trained on are the runs of one executable (R13): runs of two executables across
    rows are refused, naming each with its count of runs."""

    EXE_A = "a" * 64
    EXE_B = "b" * 64

    def write_runs(self, k0=None, k1=None, executables=(None, None)):
        """The fixture's runs, K0 and K1 (the usable ones) recorded with ``executables``."""
        identity = self.identity
        write_store_run(
            self.store,
            K0,
            [("a", "a-0000"), ("a", "a-0001")],
            k0 or stored_k0(),
            identity,
            executable=executables[0],
        )
        write_store_run(
            self.store,
            K1,
            [("a", "a-0002")],
            k1 or stored_k1(),
            identity,
            executable=executables[1],
        )

    def test_known_good_one_executable_is_recorded(self):
        """K0 and K1 both by EXE_A: the data names it."""
        self.write_runs(executables=(self.EXE_A, self.EXE_A))
        self.assertEqual(self.data(sets=("a",)).executable_sha256, self.EXE_A)

    def test_records_naming_no_executable_give_none(self):
        """Hand-written records with empty key_fields (the other tests' fixture): None."""
        self.assertIsNone(self.data(sets=("a",)).executable_sha256)

    def test_known_bad_runs_of_two_executables_across_rows_are_refused(self):
        """K0 (rows a-0000, a-0001) by EXE_A and K1 (a-0002) by EXE_B: each row has one usable
        run, but across rows the runs are of two executables, so training is refused, naming both
        with one run each."""
        self.write_runs(executables=(self.EXE_A, self.EXE_B))
        with self.assertRaises(TrainingError) as caught:
            self.data(sets=("a",))
        message = str(caught.exception)
        self.assertIn("were made by 2 executables", message)
        self.assertIn(f"{self.EXE_A}: 1 run(s)", message)
        self.assertIn(f"{self.EXE_B}: 1 run(s)", message)
        self.assertIn("the remedy is a new store", message)

    def test_known_bad_a_run_with_no_recorded_executable_beside_one_with_one(self):
        """An unrecorded executable is not taken to equal a recorded one."""
        self.write_runs(executables=(self.EXE_A, None))
        with self.assertRaisesRegex(TrainingError, "unrecorded: 1 run"):
            self.data(sets=("a",))

    def write_fields(self, inputs: tuple[str, str], binaries: tuple[str, str]) -> None:
        """K0 and K1 keyed by EXE_A with ``inputs`` as their inputs hashes, their attempts made by
        ``binaries`` (the binary each attempt records)."""
        for key, rows, values, digest, binary in (
            (K0, [("a", "a-0000"), ("a", "a-0001")], stored_k0(), inputs[0], binaries[0]),
            (K1, [("a", "a-0002")], stored_k1(), inputs[1], binaries[1]),
        ):
            fields = {"executable_sha256": self.EXE_A, "inputs_sha256": digest}
            write_store_run(self.store, key, rows, values, self.identity, key_fields=fields)
            path = self.store / "runs" / key / "record.json"
            record = json.loads(path.read_text())
            record["attempts"][-1]["executable_sha256"] = binary
            path.write_text(json.dumps(record))

    def test_known_bad_runs_of_two_inputs_hashes_across_rows_are_refused(self):
        """K0 and K1 of one executable but two inputs hashes: refused, naming inputs_sha256 and
        each hash with one run."""
        self.write_fields(("1" * 64, "2" * 64), (self.EXE_A, self.EXE_A))
        with self.assertRaises(TrainingError) as caught:
            self.data(sets=("a",))
        message = str(caught.exception)
        self.assertIn("inputs_sha256", message)
        self.assertIn(f"{'1' * 64}: 1 run(s)", message)
        self.assertIn(f"{'2' * 64}: 1 run(s)", message)

    def test_known_good_two_member_binaries_of_one_executable_train(self):
        """K0 and K1 of one executable and one inputs hash, their attempts made by two binaries of
        the store's lineage (the canonical hash one): the rows train."""
        self.write_fields(("1" * 64, "1" * 64), (self.EXE_A, self.EXE_B))
        data = self.data(sets=("a",))
        self.assertEqual(data.executable_sha256, self.EXE_A)
        self.assertEqual(len(data.runs), 3)

    def test_the_refusal_exits_1_through_emulate(self):
        """``emulate --train a`` on the mixed store prints the refusal and exits 1."""
        import contextlib
        import io
        from unittest import mock

        import mimic_bench.cli as cli

        self.write_runs(executables=(self.EXE_A, self.EXE_B))
        out, err = io.StringIO(), io.StringIO()
        argv = ["emulate", "--spec", str(self.spec_path), "--train", "a", "--restarts", "0"]
        with mock.patch.object(cli, "REPO_ROOT", self.root):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                status = cli.main(argv)
        self.assertEqual(status, 1, out.getvalue() + err.getvalue())
        self.assertRegex(err.getvalue(), r"^error: .*were made by 2 executables")


K6 = f"{0xA6:064x}"
"""A run of the proposed set ``p``'s first row."""


class TestProposedSet(StoreCase):
    """A stored proposed set is read beside a spec set, through the store's resolver."""

    POINTS = [[0.25, 0.75, 0.5], [0.5, 0.5, 1.0]]
    """``p``'s unit points: u_Alpha, u_Gamma and the drawn SubSteps coordinate."""

    def setUp(self):
        super().setUp()
        self.proposed = write_proposed_design(self.spec, "p", self.POINTS, seed=3)
        write_store_run(self.store, K6, [("p", "p-0000")], stored_k1(), self.identity)

    def test_known_good_a_spec_set_and_a_proposed_set_together(self):
        """Set a's three usable rows, then p-0000 (K6, K1's values); p-0001 has no run. p's X row
        holds its own unit coordinates: 0.25, 0.75, the u_SubSteps of its rounded SubSteps, and
        its drawn inert coordinate; its outputs equal K1's row."""
        data = self.data(sets=("a", "p"))
        self.assertEqual(
            [(run.key, run.set, run.row_id) for run in data.runs],
            [(K0, "a", "a-0000"), (K0, "a", "a-0001"), (K1, "a", "a-0002"), (K6, "p", "p-0000")],
        )
        row = self.proposed.rows[0]
        self.assertEqual(data.X[3].tolist(), [row.value(name) for name in data.inputs])
        self.assertEqual(data.X[3, :2].tolist(), [0.25, 0.75])
        np.testing.assert_array_equal(data.Y[3], data.Y[2])
        self.assertIn(
            ("p", "p-0001", (), NO_RUN),
            [(e.set, e.row_id, e.keys, e.reason) for e in data.excluded],
        )
        spec_only = self.data(sets=("a",))
        np.testing.assert_array_equal(spec_only.X, data.X[:3])

    def test_known_bad_a_proposed_set_refused_by_the_resolver(self):
        """An edited proposed CSV and an unstored proposed name are the resolver's refusals
        (SobolDesignError, exit 1), not a spec set's TrainingError."""
        with self.assertRaisesRegex(SobolDesignError, "not one of the spec's sets"):
            self.data(sets=("a", "q"))
        path = self.store / "designs" / "p.csv"
        lines = path.read_text().splitlines(keepends=True)
        cells = lines[1].split(",")
        cells[1] = repr(0.125)
        path.write_text("".join([lines[0], ",".join(cells), *lines[2:]]))
        with self.assertRaisesRegex(SobolDesignError, "SHA-256"):
            self.data(sets=("a", "p"))


class TestColumns(StoreCase):
    """Every column's value and variance worked out by hand, for each kind."""

    def setUp(self):
        super().setUp()
        self.trained = self.data()

    def value(self, statistic, label, row=0):
        index = self.column(self.trained, statistic, label)
        return self.trained.Y[row, index], self.trained.V[row, index]

    def test_column_metadata_and_order(self):
        """Spec order, each statistic's target columns in order: the labels the target side
        names (one function, target_columns, gives both)."""
        expected = [column_id(c) for s in self.spec.statistics for c in target_columns(s)]
        self.assertEqual([column_id(c) for c in self.trained.columns], expected)
        self.assertEqual(
            expected[:3], [("mf", "[9, 9.1)"), ("mf", "[9.1, 9.2)"), ("mf", "[9.2, 9.3)")]
        )
        frac = [c for c in self.trained.columns if c.statistic == "frac"]
        self.assertEqual(
            [(c.label, c.group, c.centre, c.snapshot) for c in frac],
            [("snap004", "frac", None, 4), ("snap003", "frac", None, 3)],
        )

    def test_mass_function(self):
        """K0: log10(4e-3) = -2.397940008672037 with LOG10E^2 / 4 = 0.04715292425290347; an empty
        bin has no value (and no variance); log10(1e-3) = -3 with LOG10E^2 / 1."""
        assert_approx(self.value("mf", "[9, 9.1)"), [-2.397940008672037, 0.04715292425290347])
        y, v = self.value("mf", "[9.1, 9.2)")
        self.assertTrue(math.isnan(y) and math.isnan(v))
        assert_approx(self.value("mf", "[9.2, 9.3)"), [-3.0, 0.18861169701161387])
        # K1: log10(2e-3) = -2.6989700043360187 with LOG10E^2 / 2 = 0.09430584850580694.
        assert_approx(
            self.value("mf", "[9, 9.1)", row=2), [-2.6989700043360187, 0.09430584850580694]
        )

    def test_mass_function_transform_floors_the_count_at_one(self):
        """The transform itself gives an empty bin NaN with variance LOG10E^2 / max(0, 1); the
        training data blanks the variance of a NaN value."""
        statistic = self.spec.statistics[0]
        columns = statistic_columns_of(self.spec, statistic, stored_k0()["mf"])
        self.assertTrue(math.isnan(columns[1].y))
        assert_approx(columns[1].variance, LOG10E2)

    def test_binned_median(self):
        """K0 bin [9, 10): median 6.5 of 3, variance (1.2533 x (6.84 - 6.16) / 2)^2 / 3 =
        (1.2533 x 0.34)^2 / 3 = 0.426122^2 / 3 = 0.181579958884 / 3 = 0.060526652961333;
        bin [10, 11]: one galaxy, below min_count 2, no value."""
        assert_approx(self.value("median", "[9, 10)"), [6.5, 0.060526652961333])
        self.assertEqual(MEDIAN_EFFICIENCY, 1.2533)
        self.assertTrue(math.isnan(self.value("median", "[10, 11)")[0]))
        # K1: median 7 with p16 = p84 = 7: a zero variance, floored to 1e-10.
        assert_approx(self.value("median", "[9, 10)", row=2), [7.0, VARIANCE_FLOOR])

    def test_density(self):
        """K0 snapshot 4: log10 0.7 = -0.15490195998574316 with LOG10E^2 x 14.5 / 7^2 =
        0.18861169701161387 x 0.29591836734693877 = 0.05581366340547676; snapshot 3: log10 0.4 =
        -0.3979400086720376 with LOG10E^2 x 16 / 4^2 = LOG10E^2; snapshot 2: a zero sum, no value
        and no variance. The mass density: log10 2 = 0.3010299956639812 with LOG10E^2 x 200 /
        20^2 = LOG10E^2 / 2 = 0.09430584850580694."""
        assert_approx(self.value("dens", "snap004"), [-0.15490195998574316, 0.05581366340547676])
        assert_approx(self.value("dens", "snap003"), [-0.3979400086720376, LOG10E2])
        y, v = self.value("dens", "snap002")
        self.assertTrue(math.isnan(y) and math.isnan(v))
        assert_approx(self.value("mdens", "snap004"), [0.3010299956639812, 0.09430584850580694])

    def test_density_known_bad_volume_does_not_enter_the_variance(self):
        """The variance uses the raw sums (free of the volume): dividing the sum of squares by
        the squared density instead gives 14.5 / 0.49 x LOG10E^2 = 5.58, not 0.0558."""
        _, v = self.value("dens", "snap004")
        self.assertNotAlmostEqual(v, LOG10E2 * 14.5 / 0.7**2)

    def test_fraction_above_from_its_extension_file(self):
        """K0 snapshot 4: 3 / 10 = 0.3 with 0.3 x 0.7 / 10 = 0.021; snapshot 3: 0 / 4 = 0 with a
        zero variance, floored to 1e-10. K1: 5 / 10 = 0.5 with 0.025; 4 / 4 = 1, floored."""
        assert_approx(self.value("frac", "snap004"), [0.3, 0.021])
        assert_approx(self.value("frac", "snap003"), [0.0, VARIANCE_FLOOR])
        assert_approx(self.value("frac", "snap004", row=2), [0.5, 0.025])
        assert_approx(self.value("frac", "snap003", row=2), [1.0, VARIANCE_FLOOR])
        self.assertEqual(
            self.spec.registry.entry("column transform", "fraction_above").source, COLUMNS_FILE
        )

    def test_fraction_above_with_no_galaxies_has_no_value(self):
        """N = 0: no fraction (NaN); the binomial variance's N is floored at 1."""
        statistic = self.spec.statistics[-1]
        columns = statistic_columns_of(self.spec, statistic, {"n": [0, 4], "above": [0, 2]})
        self.assertTrue(math.isnan(columns[0].y))
        assert_approx([columns[1].y, columns[1].variance], [0.5, 0.0625])

    def test_floored_variances_are_counted_per_column(self):
        """Floored: the median's [9, 10) once (K1's zero), frac snap003 three times (K0's zero on
        two rows, K1's); nothing else."""
        floored = {
            column_id(c): n
            for c, n in zip(self.trained.columns, self.trained.floored, strict=True)
            if n
        }
        self.assertEqual(floored, {("median", "[9, 10)"): 1, ("frac", "snap003"): 3})
        finite = np.isfinite(self.trained.Y)
        self.assertTrue(np.all(self.trained.V[finite] >= VARIANCE_FLOOR))
        self.assertTrue(np.all(np.isnan(self.trained.V[~finite])))

    def test_supported_and_unsupported_columns(self):
        """mf [9.1, 9.2) is empty in every run and the median's [10, 11] too: sparse (finite in
        0 of 3); dens snap002 is finite in 1 of 3 rows (K0's two rows have a zero sum): sparse;
        mf [9.2, 9.3) is -3 in both runs: constant. Every other column is supported."""
        unsupported = {
            column_id(e.column): (e.reason, round(e.finite_fraction, 6))
            for e in self.trained.unsupported
        }
        self.assertEqual(
            unsupported,
            {
                ("mf", "[9.1, 9.2)"): ("sparse", 0.0),
                ("mf", "[9.2, 9.3)"): ("constant", 1.0),
                ("median", "[10, 11)"): ("sparse", 0.0),
                ("dens", "snap002"): ("sparse", round(1 / 3, 6)),
            },
        )
        for column, supported in zip(self.trained.columns, self.trained.supported, strict=True):
            self.assertEqual(supported, column_id(column) not in unsupported)

    def test_fixed_columns_are_read_without_screening(self):
        """A fixed list reads exactly those columns, in the order given, with the floor applied
        and no screening: a sparse column stays, supported."""
        names = [("frac", "snap003"), ("mf", "[9.1, 9.2)"), ("dens", "snap004")]
        data = self.data(columns=names)
        self.assertEqual([column_id(c) for c in data.columns], names)
        self.assertEqual(data.supported, (True, True, True))
        self.assertEqual(data.unsupported, ())
        self.assertEqual(data.floored, (3, 0, 0))
        self.assertTrue(np.all(np.isnan(data.Y[:, 1])))
        assert_approx(data.Y[0, 2], -0.15490195998574316)
        with self.assertRaisesRegex(TrainingError, "not the spec's"):
            self.data(columns=[("mf", "[9, 9.2)")])
        with self.assertRaises(TrainingError):
            self.data(columns=[("mf", "[9, 9.1)"), ("mf", "[9, 9.1)")])


class TestTransformContract(TargetCase):
    """The core's checks of a column transform's answer."""

    def bad_transform_spec(self, body: str, counts: str | None = None):
        """The fixture spec with ``fraction_above`` and a test transform file answering
        ``body`` (a return expression over ``target_columns``), with a ``counts`` method answering
        ``counts`` when given."""
        method = (
            ""
            if counts is None
            else (
                "    def counts(self, definition, reduction, target_columns):\n"
                f"        return {counts}\n"
            )
        )
        text = (
            "import numpy as np\n"
            "from mimic_bench.component_contracts import Column, column_of\n"
            "class Bad:\n"
            "    def columns(self, definition, reduction, target_columns):\n"
            f"        return {body}\n"
            f"{method}"
            "def register(registry):\n"
            "    registry.register_column_transform('fraction_above', Bad())\n"
        )
        relative = self.write_extension("ext/bad_columns.py", text)
        raw = fixture_spec_raw()
        raw["extensions"] = [FRACTION_FILE, relative]
        raw["statistics"].append(fraction_statistic())
        return self.load(raw)

    def answer(self, body: str):
        spec = self.bad_transform_spec(body)
        statistic = spec.statistics[-1]
        return statistic_columns_of(spec, statistic, {"n": [10, 4], "above": [3, 0]})

    def test_known_good_the_target_columns_with_values_pass(self):
        columns = self.answer("[column_of(c, 0.5, 0.01) for c in target_columns]")
        self.assertEqual([c.label for c in columns], ["snap004", "snap003"])

    def test_known_bad_a_mismatched_label_is_refused(self):
        """A transform renaming a column (the target side would name it otherwise) is refused."""
        body = (
            "[Column('snap4', c.statistic, c.group, c.centre, c.snapshot, 0.5, 0.01) "
            "for c in target_columns]"
        )
        with self.assertRaisesRegex(ExtensionError, "the target column is"):
            self.answer(body)

    def test_known_bad_wrong_count_order_type_and_variance_are_refused(self):
        cases = {
            "[column_of(target_columns[0], 0.5, 0.01)]": "gave 1 columns",
            "[column_of(c, 0.5, 0.01) for c in reversed(target_columns)]": "the target column",
            "[(0.5, 0.01) for c in target_columns]": "not a Column",
            "[column_of(c, 0.5, -1.0) for c in target_columns]": "non-negative variance",
            "[column_of(c, 0.5, float('nan')) for c in target_columns]": "non-negative variance",
            "[column_of(c, float('inf'), 0.01) for c in target_columns]": (
                "column 'snap004' has value inf; a value is finite, or NaN"
            ),
            "1 / 0": "ZeroDivisionError",
        }
        for body, fragment in cases.items():
            with self.subTest(body=body), self.assertRaisesRegex(ExtensionError, fragment):
                self.answer(body)

    def test_known_bad_counts_of_another_length_or_value_are_refused_naming_the_transform(self):
        """A transform's counts are checked as its columns are: one non-negative number or NaN
        per target column; a transform without ``counts`` has none."""
        good = "[column_of(c, 0.5, 0.01) for c in target_columns]"
        stored = {"n": [10, 4], "above": [3, 0]}
        for counts in ("[10, float('nan')]", "[np.int64(10), float('nan')]"):
            spec = self.bad_transform_spec(good, counts)
            with self.subTest(counts=counts):
                found = training._statistic_counts(spec, spec.statistics[-1], stored)
                self.assertEqual(found[0], 10.0)
                self.assertTrue(math.isnan(found[1]))
        spec = self.bad_transform_spec(good)
        self.assertIsNone(training._statistic_counts(spec, spec.statistics[-1], stored))
        for counts, fragment in (
            ("[1.0]", "gave 1 counts"),
            ("[-1.0, 2.0]", "column 'snap004' count -1.0"),
            ("[True, 2.0]", "column 'snap004' count True"),
            ("1 / 0", "counts\\(\\) raised ZeroDivisionError"),
        ):
            spec = self.bad_transform_spec(good, counts)
            with self.subTest(counts=counts):
                with self.assertRaisesRegex(ExtensionError, f"fraction_above.*{fragment}"):
                    training._statistic_counts(spec, spec.statistics[-1], stored)

    def test_known_bad_a_kind_without_a_transform_is_refused_naming_the_statistic(self):
        """fraction_above without its columns file has no transform: training refuses it."""
        raw = fixture_spec_raw()
        raw["extensions"] = [FRACTION_FILE]
        raw["statistics"].append(fraction_statistic())
        spec = self.load(raw)
        write_store_design(spec.store, spec, "a")
        with self.assertRaisesRegex(TrainingError, "statistic 'frac'.*no column transform"):
            training_data(spec, spec.store, ["a"])

    def test_target_and_training_sides_name_the_same_columns(self):
        """The fit definition's observed columns (the target side) carry the labels of the
        training columns of the same statistic."""
        spec = self.load(analytic_spec_raw())
        path = self.write(
            fit_raw(fit_statistic("frac", ASSUMED, {"snapshots": [4, 3]})), "fit.yaml"
        )
        from mimic_bench.fit_definition import load_fit_definition

        fit = load_fit_definition(path, spec)
        observed = [o.column.label for o in fit.observed("frac")]
        columns = statistic_columns_of(spec, spec.statistics[-1], {"n": [1, 1], "above": [0, 1]})
        self.assertEqual(observed, [c.label for c in columns])


class TestIdentity(StoreCase):
    """The training identity follows the transforms and the data; the reducer-set identity
    follows neither."""

    def test_identity_records_the_code_and_extension_hashes(self):
        data = self.data()
        self.assertEqual(
            sorted(data.code), sorted([*code_digests(TRAINING), f"extension:{COLUMNS_FILE}"])
        )
        self.assertLessEqual(
            {"statistic_columns.py", "training.py", "component_contracts.py"}, set(data.code)
        )
        self.assertEqual(data.reducer_set_identity, self.identity)
        self.assertEqual(self.data().identity, data.identity)

    def test_a_stored_value_changes_the_training_identity(self):
        before = self.data().identity
        changed = stored_k0()
        changed["multi"]["phi"][0] = 1.5e-4
        self.write_runs(k0=changed)
        self.assertNotEqual(self.data().identity, before)

    def test_a_transform_extension_file_changes_the_training_identity_only(self):
        """Editing fraction_above_columns.py's bytes changes the training identity, not the
        reducer-set identity (the file registers no statistic kind)."""
        before = self.data().identity
        path = self.root / COLUMNS_FILE
        path.write_text(path.read_text() + "\n# an edit\n")
        spec = self.load(analytic_spec_raw())
        self.assertEqual(reducer_set_identity(spec, load_mimic_helpers(self.root)), self.identity)
        self.assertNotEqual(training_data(spec, self.store, ["a", "b"]).identity, before)

    def test_a_training_version_bump_changes_the_training_identity_only(self):
        """Bumping the training code version (what an edit to statistic_columns.py that changes a
        column calls for) changes the training identity; the reducer-set identity, whose code
        mapping does not list statistic_columns.py, does not move."""
        self.assertNotIn("statistic_columns.py", code_digests(REDUCER_SET))
        before = self.data()
        bumped = CODE_VERSIONS[TRAINING] + 1
        with mock.patch.dict(CODE_VERSIONS, {TRAINING: bumped}):
            after = self.data()
        self.assertEqual(after.code, {**before.code, VERSION_KEY: str(bumped)})
        self.assertNotEqual(after.identity, before.identity)
        self.assertEqual(after.reducer_set_identity, self.identity)
        self.assertEqual(
            reducer_set_identity(self.spec, load_mimic_helpers(self.root)), self.identity
        )

    def test_unchanged_repository_file_is_the_one_hashed(self):
        """The columns file in the fixture root is this repository's."""
        self.assertEqual(
            (self.root / COLUMNS_FILE).read_bytes(), (REPO_ROOT / COLUMNS_FILE).read_bytes()
        )


class TestMinFiniteFraction(StoreCase):
    """The support rule's fraction is a setting: it decides the boundary, is validated, and joins
    the training identity only when it is not the default."""

    def test_the_boundary_of_20_rows(self):
        """One column finite in 19 of 20 rows (0.95), one in 18 (0.9)."""
        values = np.arange(20, dtype=float)
        Y = np.column_stack([values, values])
        Y[19:, 0] = np.nan
        Y[18:, 1] = np.nan
        columns = target_columns(self.spec.statistics[0])[:2]
        for fraction, expected in (
            (0.95, [None, training.SPARSE]),
            (0.9, [None, None]),
            (1.0, [training.SPARSE, training.SPARSE]),
        ):
            with self.subTest(min_finite_fraction=fraction):
                supported, unsupported = training._support(Y, columns, fraction)
                self.assertEqual([u.reason for u in unsupported], [r for r in expected if r])
                self.assertEqual(supported, tuple(r is None for r in expected))

    def test_a_refused_value_names_the_option(self):
        for value in (0, 1.2, math.nan, 10**350, "0.5", True):
            with self.subTest(value=value):
                with self.assertRaisesRegex(TrainingError, "--min-finite-fraction"):
                    TrainingOptions(min_finite_fraction=value)

    def test_options_map_to_and_from_the_non_default_record(self):
        self.assertEqual(TrainingOptions().non_default(), {})
        self.assertEqual(TrainingOptions.from_recorded(None), TrainingOptions())
        options = TrainingOptions(min_finite_fraction=0.5)
        self.assertEqual(options.non_default(), {"min_finite_fraction": 0.5})
        self.assertEqual(TrainingOptions.from_recorded(options.non_default()), options)

    def test_one_and_one_point_zero_are_one_setting(self):
        whole, real = TrainingOptions(1), TrainingOptions(1.0)
        self.assertIsInstance(whole.min_finite_fraction, float)
        self.assertEqual(whole.non_default(), real.non_default())
        self.assertEqual(
            training_identity("r", {}, "d", whole), training_identity("r", {}, "d", real)
        )

    def test_the_options_join_the_identity_document_only_when_not_default(self):
        document = {"reducer_set_identity": "r", "code": {"f": "c"}, "data": "d"}
        default = training_identity("r", {"f": "c"}, "d")
        self.assertEqual(default, sha256_bytes(canonical_json(document).encode()))
        changed = training_identity("r", {"f": "c"}, "d", TrainingOptions(0.5))
        self.assertEqual(
            changed,
            sha256_bytes(
                canonical_json({**document, "options": {"min_finite_fraction": 0.5}}).encode()
            ),
        )
        self.assertNotEqual(changed, default)

    def test_a_non_default_fraction_changes_the_support_and_the_identity(self):
        """dens snap002 is finite in 1 of 3 rows: sparse by default, past that rule (and constant,
        its one value) at 0.3."""
        default = self.data()
        loose = self.data(options=TrainingOptions(min_finite_fraction=0.3))
        reasons = [
            {column_id(u.column): u.reason for u in data.unsupported} for data in (default, loose)
        ]
        self.assertEqual(default.options, TrainingOptions())
        self.assertEqual(reasons[0][("dens", "snap002")], training.SPARSE)
        self.assertEqual(reasons[1][("dens", "snap002")], training.CONSTANT)
        self.assertEqual(loose.options.non_default(), {"min_finite_fraction": 0.3})
        self.assertNotEqual(loose.identity, default.identity)
        self.assertEqual(self.data().identity, default.identity)


class TestFloorEmpty(StoreCase):
    """Floored-count training: with ``floor_empty`` an empty mass-function bin whose volume is
    recorded trains on its count-floored upper bound; every other value reads as without it."""

    def setUp(self):
        super().setUp()
        self.write_floor_runs()
        self.plain = self.data()
        self.flagged = self.data(options=TrainingOptions(floor_empty=True))
        self.index = self.column(self.flagged, "mf", "[9.1, 9.2)")

    def test_known_good_an_empty_bin_trains_on_its_floored_value(self):
        """K1's empty mf [9.1, 9.2) (row 2): log10(1 / (1e6 x (9.2 - 9.1))) = log10(1e-5) = -5
        (to the rounding of the width) with LOG10E^2 / max(0, 1) = 0.18861169701161387; K0's two
        rows hold log10(2e-3). Unflagged, the same bin is NaN."""
        y, v = self.flagged.Y[:, self.index], self.flagged.V[:, self.index]
        self.assertAlmostEqual(y[2], -5.0, places=12)
        self.assertAlmostEqual(v[2], LOG10E2, places=15)
        assert_approx(y[:2], [math.log10(2e-3)] * 2)
        self.assertTrue(math.isnan(self.plain.Y[2, self.index]))
        self.assertEqual(self.flagged.count_floored[self.index], 1)
        self.assertEqual(sum(self.flagged.count_floored), 1)
        self.assertEqual(self.plain.count_floored, (0,) * len(self.plain.columns))

    def test_the_option_changes_the_identity_and_the_default_does_not(self):
        self.assertNotEqual(self.flagged.identity, self.plain.identity)
        self.assertEqual(self.data(options=TrainingOptions()).identity, self.plain.identity)
        self.assertEqual(self.flagged.options.non_default(), {"floor_empty": True})

    def test_every_other_column_is_the_unflagged_value(self):
        """The binned median, the densities and frac (transforms without floored_columns, each
        with a recorded volume) and multi (a mass function with no recorded volume, its empty
        middle bin NaN) are unchanged."""
        others = [i for i in range(len(self.plain.columns)) if i != self.index]
        np.testing.assert_array_equal(self.flagged.Y[:, others], self.plain.Y[:, others])
        np.testing.assert_array_equal(self.flagged.V[:, others], self.plain.V[:, others])
        self.assertTrue(
            np.all(
                np.isnan(self.flagged.Y[:, self.column(self.flagged, "multi", "[10.049, 10.1475)")])
            )
        )
        statistics = {self.flagged.columns[i].statistic for i in others}
        self.assertEqual(statistics, {"mf", "multi", "median", "dens", "mdens", "frac"})

    def test_both_options_join_one_mapping_and_a_refused_flag_names_it(self):
        both = TrainingOptions(min_finite_fraction=0.5, floor_empty=True)
        mapping = {"min_finite_fraction": 0.5, "floor_empty": True}
        self.assertEqual(both.non_default(), mapping)
        self.assertEqual(TrainingOptions.from_recorded(mapping), both)
        document = {"reducer_set_identity": "r", "code": {}, "data": "d", "options": mapping}
        self.assertEqual(
            training_identity("r", {}, "d", both),
            sha256_bytes(canonical_json(document).encode()),
        )
        with self.assertRaisesRegex(TrainingError, "--floor-empty"):
            TrainingOptions(floor_empty=1)


class TestCounts(StoreCase):
    """The count read-out: per column, the finite fraction before flooring and the minimum and
    median count over the rows, read only on the screening path when asked."""

    def test_known_good_four_rows_worked_by_hand(self):
        """mf [9, 9.1) holds 0, 3, 5 and 8 objects: finite in 3 of 4 rows (0.75), minimum 0,
        median (3 + 5) / 2 = 4. dens snap002 (no counts) and frac (an extension transform without
        counts) give NaN counts; mf [9.2, 9.3) is finite in every row."""
        self.write_four_runs()
        data = self.data(sets=["a"], read_counts=True)
        self.assertEqual(data.counts[self.column(data, "mf", "[9, 9.1)")], (0.75, 0.0, 4.0))
        self.assertEqual(data.counts[self.column(data, "mf", "[9.2, 9.3)")], (1.0, 1.0, 1.0))
        # The binned median's [9, 10) holds 3, 2, 3 and 2 objects (K0's, K1's): median 2.5.
        self.assertEqual(data.counts[self.column(data, "median", "[9, 10)")], (1.0, 2.0, 2.5))
        for statistic, label, fraction in (("dens", "snap002", 0.5), ("frac", "snap004", 1.0)):
            found = data.counts[self.column(data, statistic, label)]
            self.assertEqual(found[0], fraction)
            self.assertTrue(math.isnan(found[1]) and math.isnan(found[2]))

    def test_the_fraction_is_taken_before_flooring(self):
        """mf [9.1, 9.2) is finite in 2 of 3 rows before flooring and in every row after it."""
        self.write_floor_runs()
        data = self.data(read_counts=True, options=TrainingOptions(floor_empty=True))
        index = self.column(data, "mf", "[9.1, 9.2)")
        self.assertTrue(np.all(np.isfinite(data.Y[:, index])))
        self.assertEqual(data.counts[index], (2 / 3, 0.0, 2.0))

    def test_counts_are_read_only_on_the_screening_path_when_asked(self):
        self.assertEqual(len(self.data(read_counts=True).counts), len(self.data().columns))
        self.assertEqual(self.data().counts, ())
        self.assertEqual(self.data(columns=[("mf", "[9, 9.1)")], read_counts=True).counts, ())


PLANNED_TEMPLATE = """\
model:
  name: fixmodel
simulation:
  name: fixsim
output:
  output_directory: output
  output_filename: model
  output_format: hdf5
  snapshot_list: [0]
SubSteps: 10
modules:
  parameters:
    Alpha: 0.05
    Beta: 3.0
    Gamma: 0.0
    Mode: 2
    Label: some text
"""
"""The fixture's template with the keys a run file needs (the fixture's own has only the model,
simulation and parameters, which is all its hand-written records use)."""

INPUTS = "c" * 64
"""The inputs hash the planned records carry."""


class PlannedStore(StoreCase):
    """A store whose records are the runs the spec plans for set ``a`` (their ``key_fields`` and
    keys from :func:`mimic_bench.store.plan_runs`), as the ``run`` command writes them."""

    EXE_A = "a" * 64
    EXE_B = "b" * 64

    def write_runs(self, k0=None, k1=None):
        """No hand-written runs: each test writes the planned ones."""

    def setUp(self):
        super().setUp()
        self.spec.template.write_text(PLANNED_TEMPLATE)

    def template(self) -> dict:
        return parse_template(self.spec.template.read_bytes(), self.spec.template)

    def plan(self, set_name="a", executable=None, inputs=None) -> list:
        design = stored_design(self.spec, self.store, set_name)
        return plan_runs(
            self.spec, self.template(), design, executable or self.EXE_A, inputs or INPUTS
        )

    def write_planned(self, planned, statistics=None):
        """Write each planned run as a verified, reduced stored run."""
        for number, run in enumerate(planned):
            stats = statistics or (stored_k0() if number % 2 == 0 else stored_k1())
            write_store_run(
                self.store, run.key, list(run.rows), stats, self.identity, key_fields=run.fields
            )

    def change_held(self, text="Beta: 4.0"):
        """Change a held template parameter (Beta 3.0)."""
        self.spec.template.write_text(PLANNED_TEMPLATE.replace("Beta: 3.0", text))


UNCHANGED_RUNS = [
    ("667e1448eafd3b9b4052961d41ed20d0030ab2f6ec9a945be690dd0231ea90e1", "a-0000"),
    ("87dd5f8185aa640db1401ffafad359ed7243f16840b82f1af1c829c7b03236f5", "a-0001"),
    ("ca38c067a781231b4d396fcac58c10db8140c85e366960bd7d935cdc12666ccc", "a-0002"),
    ("9ab8a0aa5285391cc7b9b78060689698a6296757038baebb25e41fefec8e0478", "a-0003"),
]
"""The runs of :class:`TestStaleRuns`' unchanged store, recorded from the code before the
stale-run rule: the planned key of each row of set ``a``."""

UNCHANGED_IDENTITY = "bcfaf158b9c849b0070c2c0ff1028a543cbebca95e69c717dd8e1e4dc454f60a"
"""The training identity the code before the stale-run rule gave on that store."""

UNCHANGED_X_FIRST_ROW = [
    0.6504268515855074,
    0.9173101615160704,
    0.11328275255937845,
    0.9323312602937222,
]
"""Its first X row, as the same code gave it."""


class TestStaleRuns(PlannedStore):
    """A design row trains on a stored run only when it is the run the current spec and template
    plan for it, apart from the executable's and the inputs' hash, which the record gives."""

    def test_known_good_a_store_of_planned_runs_is_unchanged(self):
        """Every record is what the spec plans: no row is excluded, and the rows, X, the
        executable and the identity are what the code before the rule gave."""
        self.write_planned(self.plan())
        data = self.data(sets=("a",))
        self.assertEqual(data.excluded, ())
        self.assertEqual([(run.key, run.row_id) for run in data.runs], UNCHANGED_RUNS)
        self.assertEqual(data.executable_sha256, self.EXE_A)
        self.assertEqual(data.X[0].tolist(), UNCHANGED_X_FIRST_ROW)
        self.assertEqual(data.identity, UNCHANGED_IDENTITY)

    def test_known_bad_a_changed_held_parameter_with_no_re_run_is_refused(self):
        """After Beta (held) changes in the template and nothing is re-run, every stored run is
        stale: training is refused, naming the key fields."""
        self.write_planned(self.plan())
        self.change_held()
        with self.assertRaises(TrainingError) as caught:
            self.data(sets=("a",))
        message = str(caught.exception)
        self.assertIn(f"{training.STALE_RUN} (differs in parameters, run_file_sha256)", message)
        self.assertIn("4 row(s) excluded", message)

    def test_the_stale_refusal_exits_1_through_emulate(self):
        """``emulate --train a`` after the template changed prints the refusal and exits 1."""
        import contextlib
        import io

        import mimic_bench.cli as cli

        self.write_planned(self.plan())
        self.change_held()
        out, err = io.StringIO(), io.StringIO()
        argv = ["emulate", "--spec", str(self.spec_path), "--train", "a", "--restarts", "0"]
        with mock.patch.object(cli, "REPO_ROOT", self.root):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                status = cli.main(argv)
        self.assertEqual(status, 1, out.getvalue() + err.getvalue())
        self.assertRegex(err.getvalue(), r"^error: .*differs in parameters, run_file_sha256")

    def test_a_partial_re_run_trains_on_the_new_runs_and_excludes_the_rest(self):
        """After the change, two rows are re-run: they train on their new runs, the other two are
        excluded as stale, and no row is excluded as listed by several usable runs."""
        self.write_planned(self.plan())
        self.change_held()
        again = self.plan()
        self.write_planned(again[:2])
        data = self.data(sets=("a",))
        self.assertEqual(
            [(run.key, run.row_id) for run in data.runs],
            [(again[0].key, "a-0000"), (again[1].key, "a-0001")],
        )
        self.assertEqual(
            [(e.row_id, e.reason) for e in data.excluded],
            [
                ("a-0002", f"{training.STALE_RUN} (differs in parameters, run_file_sha256)"),
                ("a-0003", f"{training.STALE_RUN} (differs in parameters, run_file_sha256)"),
            ],
        )
        self.assertFalse([e for e in data.excluded if e.reason.startswith(training.SEVERAL_RUNS)])

    def test_a_stale_run_is_not_counted_among_the_usable_ones(self):
        """Row a-0000 is listed by its old (stale) run and its re-run: it trains on the re-run
        alone, never excluded as listed by two usable runs."""
        self.write_planned(self.plan())
        self.change_held()
        again = self.plan()
        self.write_planned(again)
        data = self.data(sets=("a",))
        self.assertEqual([run.key for run in data.runs], [run.key for run in again])
        self.assertEqual(data.excluded, ())

    def test_a_changed_spec_box_is_stale(self):
        """A record whose box is not the spec's differs in that key field."""
        planned = self.plan()
        for run in planned:
            run.fields["last_file"] = 99
        self.write_planned(planned)
        with self.assertRaisesRegex(TrainingError, r"differs in last_file\)"):
            self.data(sets=("a",))

    def test_known_bad_usable_runs_of_two_executables_name_the_executable(self):
        """Row a-0000 run by two executables: excluded, the reason naming executable_sha256; the
        other rows train."""
        self.write_planned(self.plan())
        self.write_planned(self.plan(executable=self.EXE_B)[:1])
        data = self.data(sets=("a",))
        entry = next(e for e in data.excluded if e.row_id == "a-0000")
        self.assertEqual(entry.reason, f"{training.SEVERAL_RUNS} (differ in executable_sha256)")
        self.assertEqual(len(entry.keys), 2)
        self.assertEqual([run.row_id for run in data.runs], ["a-0001", "a-0002", "a-0003"])

    def test_known_bad_the_refusal_for_two_executables_or_inputs_names_a_new_store(self):
        """Rows run twice, by two executables or on two inputs hashes: nothing trains, and the
        refusal names the differing field, says the runs are not combined and that the remedy is a
        new store, not new runs. When only some rows are of that kind it gives that one remedy for
        the whole request."""
        for field, other in (
            ("executable_sha256", {"executable": self.EXE_B}),
            ("inputs_sha256", {"inputs": "d" * 64}),
        ):
            with self.subTest(field=field):
                shutil.rmtree(self.store / "runs", ignore_errors=True)
                self.write_planned(self.plan())
                self.write_planned(self.plan(**other))
                with self.assertRaises(TrainingError) as caught:
                    self.data(sets=("a",))
                message = str(caught.exception)
                self.assertIn(f"{training.SEVERAL_RUNS} (differ in {field}): 4", message)
                self.assertIn("run the requested sets in a new store", message)
                self.assertIn("not new runs", message)
                self.assertNotIn("mimic-bench.py run", message)
        with self.subTest(case="some rows"):
            shutil.rmtree(self.store / "runs", ignore_errors=True)
            self.write_planned(self.plan()[:1])
            self.write_planned(self.plan(executable=self.EXE_B)[:1])
            with self.assertRaises(TrainingError) as caught:
                self.data(sets=("a",))
            message = str(caught.exception)
            self.assertIn("run the requested sets in a new store", message)
            self.assertIn(f"{training.SEVERAL_RUNS} (differ in executable_sha256): 1", message)
            self.assertIn(f"{training.NO_RUN}: 3", message)
            self.assertNotIn("mimic-bench.py run", message)

    def test_a_record_without_the_run_files_fields_is_not_checked(self):
        """Records whose key_fields are the executable alone (as for the empty ones, which the
        other tests write) are used as before, even with a template that cannot plan a run."""
        self.spec.template.write_text("model:\n  name: fixmodel\n")
        for key, row in ((K0, "a-0000"), (K1, "a-0001")):
            write_store_run(
                self.store, key, [("a", row)], stored_k1(), self.identity, executable=self.EXE_A
            )
        data = self.data(sets=("a",))
        self.assertEqual([run.key for run in data.runs], [K0, K1])

    def stamp_run_inputs(self, planned, run_inputs) -> None:
        """Record ``run_inputs`` on each planned run's latest attempt, as the store writes it."""
        for run in planned:
            path = self.store / "runs" / run.key / "record.json"
            record = json.loads(path.read_text())
            record["attempts"][-1]["run_inputs"] = dict(run_inputs)
            path.write_text(json.dumps(record, indent=2))

    def test_a_run_recorded_under_other_run_time_inputs_is_stale(self):
        """Runs recorded under the current run-time inputs train as before; two recorded under
        another simulation_info.yaml are excluded as stale, naming the role, and the others train;
        when every run is, training is refused naming it."""
        planned = self.plan()
        self.write_planned(planned)
        current = run_time_inputs(self.spec)
        self.stamp_run_inputs(planned, current)
        data = self.data(sets=("a",))
        self.assertEqual(data.excluded, ())
        self.assertEqual(data.identity, UNCHANGED_IDENTITY)
        other = {**current, "simulation_info": "0" * 64}
        self.stamp_run_inputs(planned[:2], other)
        data = self.data(sets=("a",))
        reason = f"{training.STALE_RUN} (differs in run-time input simulation_info)"
        self.assertEqual(
            [(e.row_id, e.reason) for e in data.excluded],
            [("a-0000", reason), ("a-0001", reason)],
        )
        self.assertEqual([run.row_id for run in data.runs], ["a-0002", "a-0003"])
        self.stamp_run_inputs(planned, other)
        with self.assertRaises(TrainingError) as caught:
            self.data(sets=("a",))
        message = str(caught.exception)
        self.assertIn(f"{reason}: 4", message)
        # The run command refuses those keys: the remedy is the file or a new store, not a re-run.
        self.assertIn("restore the changed file named above", message)
        self.assertIn("in a new store", message)
        self.assertNotIn("mimic-bench.py run", message)
        self.assertNotIn("--retry-failed to re-run", message)

    def test_a_run_without_run_time_inputs_is_not_checked(self):
        """Records that record no run-time inputs (every run stored before they were recorded)
        are used as before, and the current inputs are not even read."""
        self.write_planned(self.plan())
        refuse = mock.Mock(side_effect=AssertionError("run-time inputs read"))
        with mock.patch.object(training, "run_time_inputs", refuse):
            data = self.data(sets=("a",))
        self.assertEqual(data.excluded, ())
        self.assertEqual(data.identity, UNCHANGED_IDENTITY)
        refuse.assert_not_called()

    def test_a_template_that_cannot_plan_refuses_when_a_record_is_checked(self):
        """A planned record with a template that cannot carry the spec's runs is a TrainingError
        naming the template, not a crash."""
        self.write_planned(self.plan())
        self.spec.template.write_text("model:\n  name: fixmodel\n")
        with self.assertRaisesRegex(TrainingError, "run-file template cannot be used"):
            self.data(sets=("a",))


if __name__ == "__main__":
    unittest.main()
