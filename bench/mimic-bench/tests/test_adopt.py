"""The ``adopt`` command: a rebuilt ``./mimic`` admitted to a store only when it reproduces stored
runs exactly.

Every test runs against a fake Mimic root (:func:`common.fake_mimic_root`, in-process) whose store
holds the test spec's set ``test`` (two runs). :func:`common.rebuild_fake_mimic` gives another
binary with the same output, and the fake's ``shift_sfr`` mode one whose star formation rate
density moves in one value. :class:`TestEvidenceRows` checks the choice of evidence on a hand-made
table.
"""

import contextlib
import copy
import dataclasses
import io
import json
import os
import re
import shutil
import signal
import sys
import unittest
from unittest import mock

import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.adopt as adopt_module  # noqa: E402
import mimic_bench.cli as cli  # noqa: E402
import mimic_bench.store_files as store_files_module  # noqa: E402
from common import (  # noqa: E402
    FAKE_MIMIC_MODE,
    fake_calibration_mimic_script,
    fake_mimic_root,
    in_process_mimic,
    rebuild_fake_mimic,
    run_named_set,
    tmp_path,
    write_proposed_design,
)
from mimic_bench.adopt import AdoptError, adopt_command, evidence_rows  # noqa: E402
from mimic_bench.calibration_spec import load_calibration_spec  # noqa: E402
from mimic_bench.design import proposed_dimension  # noqa: E402
from mimic_bench.provenance import sha256_bytes  # noqa: E402
from mimic_bench.reduction import reducer_set_identity  # noqa: E402
from mimic_bench.statistics import load_mimic_helpers  # noqa: E402
from mimic_bench.store_files import PlannedKeysChanged, StoreError  # noqa: E402
from test_extensions import FRACTION_FILE, fraction_statistic  # noqa: E402
from test_store import BHBM, raw_mini_spec  # noqa: E402

TABLE = (
    ("s-0000", (0.125, 0.875)),
    ("s-0001", (0.5, 0.25)),
    ("s-0002", (0.875, 0.125)),
    ("s-0003", (0.125, 0.5)),
    ("s-0004", (0.375, 0.625)),
    ("s-0005", (0.875, 0.9375)),
    ("s-0006", (0.625, 0.375)),
)
"""A hand-made table of two axes: s-0000 and s-0003 tie lowest on the first axis, s-0002 and
s-0005 highest on it; s-0002 is lowest and s-0005 highest on the second; s-0004 and s-0006 tie
nearest the centre (0.125 from it on each axis)."""


class TestEvidenceRows(unittest.TestCase):
    def test_the_extremes_of_each_axis_and_the_centre_ties_by_row_id(self):
        expected = ["s-0000", "s-0002", "s-0004", "s-0005"]
        self.assertEqual(evidence_rows(TABLE), expected)
        self.assertEqual(evidence_rows(TABLE), expected)
        self.assertEqual(evidence_rows(TABLE[1:2]), ["s-0001"])


class AdoptCase(unittest.TestCase):
    """A fake root whose store holds set ``test``, run by the origin binary."""

    QUIET = staticmethod(lambda _: None)
    EXTRA_STATISTICS: list = []
    """Statistics added to the test spec's two."""
    EXTENSIONS: list = []
    """Extension files the test spec lists, relative to the repository."""

    def setUp(self):
        self.enterContext(in_process_mimic())
        self.base = tmp_path(self)
        raw = raw_mini_spec()
        raw["statistics"] += copy.deepcopy(self.EXTRA_STATISTICS)
        if self.EXTENSIONS:
            raw["extensions"] = list(self.EXTENSIONS)
        raw["store"] = str(self.base / "store")
        self.spec_path = self.base / "spec.yaml"
        self.spec_path.write_text(yaml.safe_dump(raw, sort_keys=False))
        self.root = fake_mimic_root(
            self.base, fake_calibration_mimic_script(), calibration_spec=self.spec_path
        )
        self.spec = load_calibration_spec(self.spec_path, self.root)
        self.store = self.spec.store
        self.origin = sha256_bytes((self.root / "mimic").read_bytes())
        result = run_named_set(self.spec, "test", report=self.QUIET, workers=2, timeout_s=60)
        self.assertEqual(result.status, 0)
        self.keys = [key for _, key in result.rows]
        self.lineage = self.store / "lineage.json"

    def adopt(self):
        """``mimic-bench.py adopt``; return (status, stdout, stderr)."""
        argv = ["adopt", "--spec", str(self.spec_path), "--workers", "2", "--timeout-s", "60"]
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cli, "REPO_ROOT", self.root):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                status = cli.main(argv)
        return status, out.getvalue(), err.getvalue()

    def adopt_directly(self):
        return adopt_command(self.spec_path, self.root, workers=2, timeout_s=60, report=self.QUIET)

    def trials(self) -> list:
        directory = self.store / "adoptions"
        return sorted(directory.iterdir()) if directory.is_dir() else []

    def lineage_state(self) -> bytes | None:
        return self.lineage.read_bytes() if self.lineage.exists() else None


class TestAdopt(AdoptCase):
    def test_known_good_a_rebuild_that_changes_nothing_is_adopted(self):
        """The rebuilt binary is appended as adopted; the set is then reused, a new key records
        the new binary under the origin's key, and nothing under adoptions/ is in the manifest."""
        rebuilt = rebuild_fake_mimic(self.root)
        status, out, err = self.adopt()
        self.assertEqual(status, 0, out + err)
        origin, member = json.loads(self.lineage.read_text())["members"]
        self.assertEqual((origin["role"], origin["sha256"]), ("origin", self.origin))
        self.assertEqual((member["role"], member["sha256"]), ("adopted", rebuilt))
        self.assertEqual(member["adoption"]["evidence"]["keys"], self.keys)
        self.assertEqual(member["adoption"]["statistics"]["smf_z0"]["max_abs_difference"], 0.0)
        self.assertRegex(
            out,
            r"statistic sfrd: 70 values compared .*, 14 finite column values produced, "
            r"largest absolute difference 0.0",
        )
        self.assertEqual(member["adoption"]["statistics"]["sfrd"]["finite_column_values"], 14)
        self.assertNotIn("adoptions", (self.store / "manifest.sha256").read_text())
        lines = []
        again = run_named_set(self.spec, "test", report=lines.append, workers=2, timeout_s=60)
        self.assertEqual(again.status, 0)
        self.assertIn("reused 2, reduced from kept output 0, run 0", "\n".join(lines))
        write_proposed_design(self.spec, "fresh", [[0.25] * proposed_dimension(self.spec)])
        fresh = run_named_set(self.spec, "fresh", report=self.QUIET, workers=2, timeout_s=60)
        [(_, key)] = fresh.rows
        record = json.loads((self.store / "runs" / key / "record.json").read_text())
        self.assertEqual(record["attempts"][-1]["executable_sha256"], rebuilt)
        self.assertEqual(record["key_fields"]["executable_sha256"], self.origin)

    def test_known_good_a_legacy_store_gets_its_lineage_in_one_write_after_the_evidence(self):
        """A store with no lineage.json: one write, holding the inferred origin and the member."""
        self.lineage.unlink()
        rebuilt = rebuild_fake_mimic(self.root)
        writes = []
        real = adopt_module.write_atomic

        def write(path, data):
            writes.append([member["sha256"] for member in json.loads(data)["members"]])
            self.assertEqual(path, self.lineage)
            self.assertTrue(self.trials())
            return real(path, data)

        with mock.patch.object(adopt_module, "write_atomic", write):
            self.assertEqual(self.adopt_directly(), 0)
        self.assertEqual(writes, [[self.origin, rebuilt]])

    def test_known_bad_an_output_that_differs_in_one_value_is_refused(self):
        """The error names the statistic, the field and the index and both values; the lineage is
        byte-identical, the trial directory remains, and the command exits 1."""
        before = self.lineage_state()
        rebuild_fake_mimic(self.root)
        (self.root / FAKE_MIMIC_MODE).write_text("shift_sfr")
        status, out, err = self.adopt()
        self.assertEqual(status, 1, out + err)
        match = re.search(
            r"statistic (\w+), field (\w+), index (\d+) \(row \S+, run key (\w+)\)", err
        )
        self.assertIsNotNone(match, err)
        statistic, field, index, key = match.groups()
        self.assertEqual(statistic, "sfrd")
        identity = reducer_set_identity(self.spec, load_mimic_helpers(self.root))
        path = self.store / "runs" / key / "reductions" / f"{identity}.json"
        stored = json.loads(path.read_text())["statistics"][statistic][field][int(index)]
        self.assertIn(f"stored {json.dumps(stored)}, the candidate gives ", err)
        self.assertRegex(err, r"largest absolute difference [0-9.e+-]+[1-9]")
        self.assertIn("largest relative difference", err)
        self.assertEqual(self.lineage_state(), before)
        self.assertEqual(len(self.trials()), 1)

    def test_known_bad_no_eligible_row_is_refused_naming_the_set(self):
        for key in self.keys:
            (self.store / "runs" / key / "reductions").rename(self.base / f"gone-{key}")
        before = self.lineage_state()
        with self.assertRaises(AdoptError) as caught:
            self.adopt_directly()
        self.assertIn("'test'", str(caught.exception))
        self.assertIn("a binary of the store's lineage", str(caught.exception))
        self.assertEqual(self.lineage_state(), before)
        self.assertEqual(self.trials(), [])

    def test_known_bad_a_rebuilt_run_file_that_differs_is_refused_naming_the_key(self):
        real = adopt_module.proposed_design

        def moved(spec, name, units, seed, mapping):
            return real(
                spec, name, [[(units[0][0] + 0.5) % 1.0, *units[0][1:]]] + units[1:], seed, mapping
            )

        with mock.patch.object(adopt_module, "proposed_design", moved):
            with self.assertRaises(AdoptError) as caught:
                self.adopt_directly()
        self.assertIn(self.keys[0], str(caught.exception))
        self.assertEqual(self.trials(), [])

    def test_known_bad_a_stored_run_under_other_run_time_inputs_is_refused_naming_the_role(self):
        info = self.root / "simulations" / self.spec.simulation / "simulation_info.yaml"
        info.write_text(info.read_text().replace("omega_matter: 0.25", "omega_matter: 0.26", 1))
        before = self.lineage_state()
        rebuild_fake_mimic(self.root)
        with self.assertRaises(AdoptError) as caught:
            self.adopt_directly()
        self.assertIn("simulation_info recorded ", str(caught.exception))
        self.assertEqual(self.lineage_state(), before)
        self.assertEqual(self.trials(), [])

    def test_known_bad_a_store_holding_no_recorded_run_is_refused(self):
        self.lineage.unlink()
        shutil.move(self.store / "runs", self.base / "runs-elsewhere")
        rebuild_fake_mimic(self.root)
        with self.assertRaises(AdoptError) as caught:
            self.adopt_directly()
        self.assertIn(f"{self.store}: the store holds no recorded run", str(caught.exception))
        self.assertFalse(self.lineage.exists())
        self.assertEqual(self.trials(), [])

    def test_the_origin_reverifies_records_nothing_and_each_invocation_is_a_new_trial(self):
        """The origin's adopt exits 0 with every maximum 0.0 and the lineage byte-identical; a
        second adopt under another clock value runs its evidence afresh in a new trial directory,
        the first untouched; two under one clock value get two directories."""
        before = self.lineage_state()
        now = ["2026-03-01T00:00:00+00:00"]
        with mock.patch.object(store_files_module, "_utc_now", lambda: now[0]):
            status, out, err = self.adopt()
            self.assertEqual(status, 0, out + err)
            self.assertEqual(re.findall(r"largest absolute difference (\S+)", out), ["0.0"] * 2)
            [first] = self.trials()
            files = {p: p.read_bytes() for p in first.rglob("*") if p.is_file()}
            now[0] = "2026-03-02T00:00:00+00:00"
            status, out, err = self.adopt()
        self.assertEqual(status, 0, out + err)
        self.assertIn("reused 0, reduced from kept output 0, run 2", out)
        self.assertEqual(len(self.trials()), 2)
        self.assertEqual({p: p.read_bytes() for p in first.rglob("*") if p.is_file()}, files)
        self.assertEqual(self.lineage_state(), before)
        with mock.patch.object(store_files_module, "_utc_now", lambda: "2026-04-01T00:00:00+00:00"):
            self.assertEqual(self.adopt_directly(), 0)
            self.assertEqual(self.adopt_directly(), 0)
        names = [path.name for path in self.trials()][2:]
        self.assertEqual(
            names,
            [f"{self.origin[:12]}-20260401T000000Z", f"{self.origin[:12]}-20260401T000000Z-1"],
        )

    def test_known_bad_an_interrupt_leaves_no_lock_and_the_lineage_as_it_was(self):
        rebuild_fake_mimic(self.root)
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                if legacy:
                    self.lineage.unlink()
                before = self.lineage_state()
                with mock.patch.object(adopt_module, "run_round", side_effect=KeyboardInterrupt):
                    status, out, err = self.adopt()
                self.assertEqual(status, 2, out + err)
                self.assertFalse((self.store / ".lock").exists())
                self.assertEqual(self.lineage_state(), before)

    def test_control_a_failed_adoption_leaves_a_legacy_store_without_a_lineage(self):
        """A legacy store: a differing candidate exits 1 and an interrupted evidence run exits 2,
        each leaving no lineage.json; the original binary's run then writes its origin."""
        self.lineage.unlink()
        script = (self.root / "mimic").read_bytes()
        rebuild_fake_mimic(self.root)
        (self.root / FAKE_MIMIC_MODE).write_text("shift_sfr")
        self.assertEqual(self.adopt()[0], 1)
        self.assertFalse(self.lineage.exists())
        (self.root / FAKE_MIMIC_MODE).unlink()
        real = adopt_module.run_round

        def interrupted(spec, sets, **keywords):
            return dataclasses.replace(real(spec, sets, **keywords), interrupted=True)

        with mock.patch.object(adopt_module, "run_round", interrupted):
            status, out, err = self.adopt()
        self.assertEqual(status, 2, out + err)
        self.assertFalse(self.lineage.exists())
        (self.root / "mimic").write_bytes(script)
        result = run_named_set(self.spec, "test", report=self.QUIET, workers=2, timeout_s=60)
        self.assertEqual(result.status, 0)
        [member] = json.loads(self.lineage.read_text())["members"]
        self.assertEqual(member["sha256"], self.origin)

    def test_known_bad_a_binary_replaced_before_the_evidence_round_stops_it(self):
        """The round requires the candidate captured at the start: a binary replaced before it
        stops adopt with PlannedKeysChanged, and scratch records that do not carry the candidate
        are not published."""
        rebuild_fake_mimic(self.root)
        before = self.lineage_state()
        real = adopt_module.run_round

        def replaced(spec, sets, **keywords):
            rebuild_fake_mimic(self.root, "replaced")
            return real(spec, sets, **keywords)

        with mock.patch.object(adopt_module, "run_round", replaced):
            with self.assertRaises(PlannedKeysChanged):
                self.adopt_directly()
        self.assertEqual(self.lineage_state(), before)

        def relabelled(spec, sets, **keywords):
            result = real(spec, sets, **keywords)
            for _, key in next(iter(result.sets.values())).rows:
                path = spec.store / "runs" / key / "record.json"
                record = json.loads(path.read_text())
                record["attempts"][-1]["executable_sha256"] = "0" * 64
                path.write_text(json.dumps(record))
            return result

        with mock.patch.object(adopt_module, "run_round", relabelled):
            with self.assertRaises(StoreError) as caught:
                self.adopt_directly()
        self.assertNotIsInstance(caught.exception, PlannedKeysChanged)
        self.assertIn("record.json", str(caught.exception))
        self.assertEqual(self.lineage_state(), before)

    def test_known_bad_a_signal_as_the_lock_is_taken_leaves_no_lock(self):
        """SIGINT delivered just after the lock file is created exclusively: it is deferred to the
        next checkpoint, so the lock is released and the lineage unchanged (exit 2)."""
        before = self.lineage_state()
        rebuild_fake_mimic(self.root)
        real = os.open
        sent = []

        def open_then_signal(path, *arguments, **keywords):
            descriptor = real(path, *arguments, **keywords)
            if str(path).endswith(".lock") and not sent:
                sent.append(path)
                os.kill(os.getpid(), signal.SIGINT)
            return descriptor

        with mock.patch.object(store_files_module.os, "open", open_then_signal):
            status, out, err = self.adopt()
        self.assertEqual(sent, [self.store / ".lock"])
        self.assertEqual(status, 2, out + err)
        self.assertFalse((self.store / ".lock").exists())
        self.assertEqual(self.lineage_state(), before)

    def test_known_bad_a_signal_during_a_members_reverification_exits_2(self):
        """The origin re-verified: a signal during its comparison stops it at the checkpoint
        before success is reported (exit 2), the lineage unchanged."""
        before = self.lineage_state()
        real = adopt_module._read_reduction
        sent = []

        def read_then_signal(path):
            if not sent:
                sent.append(path)
                os.kill(os.getpid(), signal.SIGINT)
            return real(path)

        with mock.patch.object(adopt_module, "_read_reduction", read_then_signal):
            status, out, err = self.adopt()
        self.assertEqual(len(sent), 1)
        self.assertEqual(status, 2, out + err)
        self.assertNotIn("is a member of the lineage and reproduces its runs", out)
        self.assertIn("adopted only if the store's lineage.json lists it", err)
        self.assertEqual(self.lineage_state(), before)

    def test_once_published_a_signal_or_a_failed_report_keeps_the_adoption(self):
        """After lineage.json is written, a signal (exit 0, never 'unchanged') or a report that
        raises (return 0) leaves the adoption committed."""
        rebuilt = rebuild_fake_mimic(self.root)
        real = adopt_module.write_atomic

        def write_then_signal(path, data):
            real(path, data)
            os.kill(os.getpid(), signal.SIGINT)

        with mock.patch.object(adopt_module, "write_atomic", write_then_signal):
            status, out, err = self.adopt()
        self.assertEqual(status, 0, out + err)
        self.assertNotIn("unchanged", err)
        self.assertEqual(json.loads(self.lineage.read_text())["members"][-1]["sha256"], rebuilt)
        again = rebuild_fake_mimic(self.root, "again")

        def report(line):
            if "adopted into" in line:
                raise OSError("stdout closed")

        status = adopt_command(self.spec_path, self.root, workers=2, timeout_s=60, report=report)
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(self.lineage.read_text())["members"][-1]["sha256"], again)


class TestRunNamedStatistic(AdoptCase):
    """A statistic named ``run`` (legal in a spec) is compared apart from the run block."""

    EXTRA_STATISTICS = [{**raw_mini_spec()["statistics"][1], "name": "run"}]

    def test_known_bad_a_changed_run_block_is_refused_beside_a_statistic_named_run(self):
        real = adopt_module._read_reduction

        def read(path):
            document = real(path)
            if "adoptions" in path.parts:
                document["run"]["box_size"] += 1.0
            return document

        before = self.lineage_state()
        rebuild_fake_mimic(self.root)
        with mock.patch.object(adopt_module, "_read_reduction", read):
            status, out, err = self.adopt()
        self.assertEqual(status, 1, out + err)
        self.assertIn("the run block, field box_size", err)
        self.assertRegex(out, r"statistic run: 70 values compared .*, 14 finite column values")
        self.assertEqual(self.lineage_state(), before)


class TestSparseStatistic(AdoptCase):
    """A binned median whose every bin falls below its minimum count: the built-in reducer writes
    counts and edges but no median, so its runs produce no finite column value."""

    EXTRA_STATISTICS = [{**BHBM, "min_count": 1000000}]

    def test_known_bad_a_statistic_whose_runs_produce_no_value_is_refused_as_vacuous(self):
        before = self.lineage_state()
        rebuild_fake_mimic(self.root)
        status, out, err = self.adopt()
        self.assertEqual(status, 1, out + err)
        self.assertIn("statistic bhbm_z0: its evidence runs produced no finite value", err)
        self.assertRegex(out, r"statistic bhbm_z0: [1-9]\d* values compared .*, 0 finite column")
        self.assertRegex(out, r"statistic smf_z0: \d+ values compared .*, [1-9]\d* finite column")
        self.assertEqual(self.lineage_state(), before)


class TestKindWithoutColumnTransform(AdoptCase):
    """A statistic of the outside ``fraction_above`` kind, its columns file not listed: no column
    transform, so its stored documents' finite numbers are what its runs produced."""

    EXTENSIONS = [FRACTION_FILE]
    EXTRA_STATISTICS = [fraction_statistic(snapshots=[63])]

    def test_known_good_an_identical_binary_is_adopted(self):
        rebuilt = rebuild_fake_mimic(self.root)
        status, out, err = self.adopt()
        self.assertEqual(status, 0, out + err)
        self.assertRegex(
            out, r"statistic frac: \d+ values compared .*, [1-9]\d* finite stored values produced"
        )
        self.assertEqual(json.loads(self.lineage.read_text())["members"][-1]["sha256"], rebuilt)
