"""The run store and the ``run`` command: keys, layout, reuse, re-runs, keep, checks and exits.

Without Mimic, every test runs against a fake Mimic root (:func:`common.fake_mimic_root` carrying
the test calibration spec ``tests/specs/mini-store-test.yaml``: its template, the package's
parameter ranges, the simulation's metadata and scale-factor list, the observation tables and an
empty tree file for each file of the box), whose ``./mimic`` (:func:`common.run_fake_mimic`)
writes a synthetic output that verifies, one line per run in a log the tests count. A mode file
makes it misbehave (exit 1, a wrong parameter MD5, an unsupported unit label, another commit, a
touched tree file, a sleep), for every run or for one run key only, so each rule of
:mod:`mimic_bench.store` is shown.

:class:`TestGoldenRunKeys` and :class:`TestRunSetUnchanged` compare run keys, and the files and
results a set run alone writes, with literals recorded before ``run_round`` was added;
:class:`TestRunRound` shows a multi-set round equal to the same sets run one after another, each
key run once, and its refusals, failures and interruption.

With Mimic, :class:`TestStoreWithMimic` fills a two-run store on mini-Millennium with this
repository's ``./mimic`` and runs the command again to show both runs reused. It skips, with the
reason, when ``./mimic`` or the tree files are absent, or when a probe run shows the executable
was built for another model or simulation.
"""

import ast
import contextlib
import decimal
import errno
import functools
import hashlib
import io
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import types
import unittest
import warnings
from pathlib import Path
from unittest import mock

import h5py
import numpy as np
import scipy
import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import common  # noqa: E402
import mimic_bench.cli as cli  # noqa: E402
import mimic_bench.design as design_module  # noqa: E402
import mimic_bench.environment as environment_module  # noqa: E402
import mimic_bench.store as store_module  # noqa: E402
import mimic_bench.store_designs as store_designs_module  # noqa: E402
import mimic_bench.store_files as store_files_module  # noqa: E402
import mimic_bench.store_inputs as store_inputs_module  # noqa: E402
from common import (  # noqa: E402
    FAKE_COMMIT,
    FAKE_MIMIC_MODE,
    FAKE_MIMIC_RUNS,
    MALFORMED_ATTEMPTS,
    REPO_ROOT,
    class_tmp_path,
    design_units,
    fake_calibration_mimic_script,
    fake_mimic_root,
    in_process_mimic,
    malform_record,
    real_mimic,
    rebuild_fake_mimic,
    require_mimic_executable,
    run_named_set,
    tmp_path,
    use_horizontal_fixture,
    write_proposed_design,
    write_synthetic_store,
)
from mimic_bench.calibration_spec import load_calibration_spec  # noqa: E402
from mimic_bench.capture import CaptureRunner  # noqa: E402
from mimic_bench.design import (  # noqa: E402
    SobolDesignError,
    parse_sobol_design,
    proposed_design,
    same_design,
    sobol_columns,
    sobol_design,
    sobol_design_text,
)
from mimic_bench.environment import LIBRARIES, _reset_cache, environment  # noqa: E402
from mimic_bench.reduction import reducer_set_identity  # noqa: E402
from mimic_bench.runfile import (  # noqa: E402
    build_calibration_run_file,
    dump_calibration_run_file,
    parse_template,
)
from mimic_bench.statistics import load_mimic_helpers  # noqa: E402
from mimic_bench.store import (
    MALFORMED_RECORD,
    OUTPUT_PLACEHOLDER,
    RUN_FILE_FIELDS,
    UNREADABLE_RECORD,
    differing_key_fields,
    key_fields,
    plan_runs,
    row_parameters,
    run_key,
    verify_stored_run,
)
from mimic_bench.store_designs import (
    SET_NAME_PATTERN,
    SpecSetNotStoredError,
    recorded_mapping,
    store_design,
    store_proposed_design,
    stored_design,
)
from mimic_bench.store_files import StoreError, StoreLock, StoreLockedError
from mimic_bench.store_inputs import INPUTS_HASH_CACHE, Lineage, read_lineage, write_lineage
from mimic_bench.training import training_data  # noqa: E402

MINI_SPEC = Path(__file__).resolve().parent / "specs" / "mini-store-test.yaml"
"""The test calibration spec: sage16 on mini-Millennium files 0-7, ``smf_z0`` and ``sfrd``."""

UNION = [27, 32, 37, 41, 48, 58, 63]
"""The sorted union of the test spec's snapshots: smf_z0 [63] and sfrd [63, 58, 48, 41, 37, 32,
27]. The template writes [63, 37, 32, 27, 23, 20, 18, 16], so 58, 48 and 41 are not in it."""

KEY_FIELDS = {
    "model",
    "simulation",
    "first_file",
    "last_file",
    "substeps",
    "parameters",
    "run_file_sha256",
    "executable_sha256",
    "inputs_sha256",
}
"""The fields a run key hashes, as the contract lists them (n07 added ``inputs_sha256``)."""

BHBM = {
    "name": "bhbm_z0",
    "kind": "binned_median",
    "x_property": "BulgeMass",
    "y_property": "BlackHoleMass",
    "snapshots": [63],
    "bins": {
        "edges": [9.0, 9.25, 9.5, 9.75, 10.0, 10.25, 10.5, 10.75, 11.0, 11.25, 11.5, 11.75, 12.0]
    },
    "min_count": 5,
    "target": {
        "table": "bhbm_scott13_davis19_sahu19",
        "x": "log10_msph",
        "y": "log10_mbh",
        "comparison_window": [0.0, 0.1],
        "conversion": {
            "x": {"function": "none", "note": "table h power not stated"},
            "y": {"function": "none", "note": "table h power not stated", "scale": "log10"},
        },
    },
}
"""A binned median at snapshot 63 (no new snapshot), whose sparse bins give NaN medians."""


def raw_mini_spec() -> dict:
    """A fresh mutable copy of the test spec."""
    return yaml.safe_load(MINI_SPEC.read_text())


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def rebuilt_manifest(store: Path) -> bytes:
    """The bytes a full rebuild (``StoreManifest(store).write()``) writes; the store's manifest is
    left as it was."""
    path = store / "manifest.sha256"
    listed = path.read_bytes()
    store_files_module.StoreManifest(store).write(report=lambda _: None)
    rebuilt = path.read_bytes()
    path.write_bytes(listed)
    return rebuilt


class StoreCase(unittest.TestCase):
    """A fake Mimic root carrying the test spec, a spec copy whose store is temporary, and
    helpers to run the command and read the store."""

    extra_statistics: list = []

    def setUp(self):
        self.base = tmp_path(self)
        raw = raw_mini_spec()
        raw["statistics"] += self.extra_statistics
        raw["store"] = str(self.base / "store")
        self.spec_path = self.write_spec(raw)
        self.root = fake_mimic_root(
            self.base, fake_calibration_mimic_script(), calibration_spec=self.spec_path
        )
        self.store = self.base / "store"

    def write_spec(self, raw: dict, name: str = "spec.yaml") -> Path:
        path = self.base / name
        path.write_text(yaml.safe_dump(raw, sort_keys=False))
        return path

    def spec(self, path: Path | None = None):
        return load_calibration_spec(path or self.spec_path, self.root)

    def command(self, *extra: str, spec: Path | None = None, set_name: str = "test"):
        """Run ``mimic-bench.py run`` against the fake root; return (status, stdout, stderr)."""
        arguments = ["run", "--spec", str(spec or self.spec_path), "--set", set_name]
        arguments += ["--workers", "2", "--timeout-s", "60", *extra]
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cli, "REPO_ROOT", self.root):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                status = cli.main(arguments)
        return status, out.getvalue(), err.getvalue()

    def mode(self, text: str) -> None:
        path = self.root / FAKE_MIMIC_MODE
        if text:
            path.write_text(text)
        elif path.exists():
            path.unlink()

    def runs_logged(self) -> int:
        path = self.root / FAKE_MIMIC_RUNS
        return len(path.read_text().splitlines()) if path.exists() else 0

    def keys(self) -> list[str]:
        runs = self.store / "runs"
        return sorted(p.name for p in runs.iterdir()) if runs.is_dir() else []

    def record(self, key: str) -> dict:
        return json.loads((self.store / "runs" / key / "record.json").read_text())

    def planned(self, spec=None):
        """The command's plan for set ``test``, computed as the command computes it."""
        spec = spec or self.spec()
        template = parse_template(spec.template.read_bytes(), spec.template)
        executable = sha256((self.root / "mimic").read_bytes())
        inputs = store_inputs_module.prepare_inputs(spec).inputs_sha256
        return plan_runs(spec, template, sobol_design(spec, "test"), executable, inputs)


class InProcessStoreCase(StoreCase):
    """A :class:`StoreCase` whose fake ``./mimic`` runs in-process
    (:func:`common.in_process_mimic`), for the classes whose time is process starts; a test that
    sleeps or signals restores the real runner (:func:`common.real_mimic`)."""

    def setUp(self):
        super().setUp()
        self.enterContext(in_process_mimic())


class TestRunKey(StoreCase):
    """The run key's fields, its stability, and what changes it."""

    def test_the_key_hashes_exactly_the_contract_fields_and_is_stable(self):
        """Two plans agree; each key is the SHA-256 of the canonical JSON of its fields."""
        first, second = self.planned(), self.planned()
        self.assertEqual([p.key for p in first], [p.key for p in second])
        self.assertEqual(len({p.key for p in first}), 2)
        spec = self.spec()
        for planned in first:
            fields = planned.fields
            self.assertEqual(set(fields), KEY_FIELDS)
            self.assertEqual(
                (fields["model"], fields["simulation"], fields["first_file"], fields["last_file"]),
                ("sage16", "mini-millennium", 0, 7),
            )
            self.assertEqual(
                fields["executable_sha256"], sha256((self.root / "mimic").read_bytes())
            )
            # The run file with the placeholder directory, hashed whole as the store writes it.
            text = dump_calibration_run_file(planned.document).encode()
            self.assertEqual(fields["run_file_sha256"], sha256(text))
            self.assertIn(OUTPUT_PLACEHOLDER.encode(), text)
            # The parameter vector is every template parameter as the run file writes it.
            template = parse_template(spec.template.read_bytes(), spec.template)
            self.assertEqual(list(fields["parameters"]), list(template["modules"]["parameters"]))
            for parameter in spec.parameters.searched:
                value = fields["parameters"][parameter.name]
                self.assertEqual(value, repr(float(value)))
            self.assertEqual(fields["parameters"]["AGNrecipe"], "2")
            # Worked out here: canonical JSON (sorted keys, no spaces), SHA-256.
            canonical = json.dumps(fields, sort_keys=True, separators=(",", ":"))
            self.assertEqual(planned.key, sha256(canonical.encode()))
            self.assertEqual(run_key(fields), planned.key)
            self.assertNotIn("InertControl", canonical)

    def test_the_inert_coordinate_does_not_change_the_key(self):
        """A row whose inert value differs maps to the same key."""
        spec = self.spec()
        template = parse_template(spec.template.read_bytes(), spec.template)
        row = sobol_design(spec, "test").rows[0]
        values = {p.name: float(row.value(p.name)) for p in spec.parameters.searched}
        document = build_calibration_run_file(
            template, spec, values, row.value("SubSteps"), OUTPUT_PLACEHOLDER
        )
        key = run_key(key_fields(document, "e" * 64, "i" * 64))
        self.assertEqual(key, run_key(key_fields(document, "e" * 64, "i" * 64)))
        self.assertNotEqual(key, run_key(key_fields(document, "f" * 64, "i" * 64)))
        self.assertNotEqual(key, run_key(key_fields(document, "e" * 64, "j" * 64)))
        self.assertNotIn("InertControl", dump_calibration_run_file(document))

    def test_a_changed_byte_outside_the_owned_paths_changes_every_key(self):
        """An owned path (output directory, snapshot list, SubSteps) in the template leaves the
        keys alone; one module line and one held parameter's text each change them all."""
        before = [p.key for p in self.planned()]
        template = self.root / "models/sage16/input/sage16_mini-millennium.yaml"
        original = template.read_text()
        owned = original.replace(
            "output_directory: output/sage16-mini-millennium", "output_directory: elsewhere"
        ).replace("SubSteps: 10", "SubSteps: 30")
        owned = owned.replace(
            "snapshot_list: [63, 37, 32, 27, 23, 20, 18, 16]", "snapshot_list: [63]"
        )
        self.assertNotEqual(owned, original)
        template.write_text(owned)
        self.assertEqual([p.key for p in self.planned()], before)
        for old, new in (
            ("- sage_satellite_stripping:       process_by_galaxy\n", ""),
            ("GlobalBaryonFraction: 0.17", "GlobalBaryonFraction: 0.170"),
        ):
            with self.subTest(change=old.strip()):
                self.assertIn(old, original)
                template.write_text(original.replace(old, new))
                after = [p.key for p in self.planned()]
                self.assertEqual(len(set(after) & set(before)), 0)
        template.write_text(original)


class TestRunFiles(StoreCase):
    """What a stored run file carries."""

    def test_the_run_file_carries_the_snapshot_union_box_substeps_and_values(self):
        """snapshot_list is the sorted union, the input block is created with the box's files,
        SubSteps and each searched value are the row's, and the inert coordinate is absent."""
        status, out, _ = self.command()
        self.assertEqual(status, 0, out)
        spec = self.spec()
        design = parse_sobol_design(self.store / "designs" / "test.csv")
        by_key = {p.key: p for p in self.planned()}
        self.assertEqual(sorted(by_key), self.keys())
        rows = {row.row_id: row for row in design.rows}
        for key in self.keys():
            text = (self.store / "runs" / key / "run.yaml").read_text()
            document = yaml.load(text, Loader=yaml.BaseLoader)
            self.assertEqual([int(s) for s in document["output"]["snapshot_list"]], UNION)
            self.assertEqual(document["input"], {"first_file": "0", "last_file": "7"})
            self.assertEqual(list(document)[:4], ["model", "simulation", "input", "output"])
            self.assertEqual(
                document["output"]["output_directory"], str((self.store / "output" / key).resolve())
            )
            self.assertNotIn("InertControl", text)
            ((row_set, row_id),) = by_key[key].rows
            row = rows[row_id]
            self.assertEqual(document["SubSteps"], str(row.value("SubSteps")))
            for parameter in spec.parameters.searched:
                self.assertEqual(
                    float(document["modules"]["parameters"][parameter.name]),
                    row.value(parameter.name),
                )
            self.assertEqual(document["modules"]["parameters"]["GlobalBaryonFraction"], "0.17")
        # The inert coordinate is in the design, never in a run file.
        self.assertIn("InertControl", design.columns)

    def check_stored_run_files(self, store: Path) -> None:
        """Each runs/<key>/run.yaml is the alias-free dump of its document, and that document with
        the output directory's value set to the placeholder dumps to what run_file_sha256 hashed.
        The substitution is made on the loaded value, so a path YAML must quote is no matter."""
        keys = sorted(p.name for p in (store / "runs").iterdir())
        self.assertEqual(len(keys), 2)
        for key in keys:
            text = (store / "runs" / key / "run.yaml").read_text()
            self.assertNotIn("&id", text)
            self.assertNotIn("*id", text)
            document = yaml.load(text, Loader=yaml.BaseLoader)
            self.assertEqual(dump_calibration_run_file(document), text)
            directory = document["output"]["output_directory"]
            self.assertEqual(directory, str((store / "output" / key).resolve()))
            document["output"]["output_directory"] = OUTPUT_PLACEHOLDER
            hashed = dump_calibration_run_file(document).encode()
            record = json.loads((store / "runs" / key / "record.json").read_text())
            self.assertEqual(sha256(hashed), record["key_fields"]["run_file_sha256"])
            self.assertEqual(run_key(record["key_fields"]), key)

    def test_the_stored_run_file_with_the_placeholder_hashes_to_the_key(self):
        """The bytes of runs/<key>/run.yaml, with the output directory's value replaced by the
        placeholder, are what run_file_sha256 hashed; the file has no YAML alias."""
        self.assertEqual(self.command()[0], 0)
        self.check_stored_run_files(self.store)

    def test_a_store_path_yaml_must_quote_still_hashes_to_the_key(self):
        raw = yaml.safe_load(self.spec_path.read_text())
        store = self.base / "store: #quoted"
        raw["store"] = str(store)
        status, out, err = self.command(spec=self.write_spec(raw, "quoted.yaml"))
        self.assertEqual(status, 0, out + err)
        text = next((store / "runs").iterdir()).joinpath("run.yaml").read_text()
        self.assertIn("output_directory: '", text)
        self.check_stored_run_files(store)


class TestStoreRules(InProcessStoreCase):
    """Layout, reuse, re-runs, deletion and keep."""

    def test_every_record_carries_every_field_the_plan_gives(self):
        """Each record the command writes holds, for its key, every key field the plan gives
        (training and rescoring check a record against the plan, and a record without the run
        file's fields is not checked), equal to the plan's, and
        :func:`~mimic_bench.store.differing_key_fields` finds nothing differing in it."""
        status, out, err = self.command()
        self.assertEqual(status, 0, out + err)
        spec = self.spec()
        template = parse_template(spec.template.read_bytes(), spec.template)
        design = sobol_design(spec, "test")
        planned = self.planned(spec)
        self.assertEqual(sorted(run.key for run in planned), self.keys())
        rows = {row.row_id: row for row in design.rows}
        for run in planned:
            fields = self.record(run.key)["key_fields"]
            self.assertEqual(fields, run.fields)
            self.assertTrue(set(run.fields) >= set(RUN_FILE_FIELDS))
            row = rows[run.rows[0][1]]
            self.assertEqual(
                differing_key_fields(
                    spec,
                    template,
                    row_parameters(spec, row),
                    int(row.value("SubSteps")),
                    run.key,
                    fields,
                ),
                [],
            )

    def test_a_first_command_runs_records_reduces_and_deletes_raw_output(self):
        status, out, err = self.command()
        self.assertEqual(status, 0, out + err)
        self.assertIn("reused 0, reduced from kept output 0, run 2, failed 0", out)
        self.assertEqual(self.runs_logged(), 2)
        spec = self.spec()
        identity = reducer_set_identity(spec, load_mimic_helpers(self.root))
        for key in self.keys():
            directory = self.store / "runs" / key
            self.assertEqual(
                sorted(p.name for p in directory.iterdir()),
                ["mimic.log", "record.json", "reductions", "run.yaml"],
            )
            record = self.record(key)
            self.assertEqual(record["key"], key)
            self.assertEqual(set(record["key_fields"]), KEY_FIELDS)
            self.assertEqual(run_key(record["key_fields"]), key)
            self.assertEqual(record["status"], "verified")
            self.assertEqual(len(record["attempts"]), 1)
            self.assertEqual(record["exit_status"], 0)
            self.assertTrue(record["verified"])
            self.assertEqual((record["hubble_h"], record["box_size"]), (0.73, 62.5))
            self.assertEqual(record["git_commit"], FAKE_COMMIT)
            self.assertEqual(list(record["reductions"]), [identity])
            # The volume of all 8 of 8 files: 62.5^3 / 0.73^3 = 244140.625 / 0.389017 Mpc^3.
            volume = record["reductions"][identity]["volume"]
            self.assertAlmostEqual(volume["value"], 244140.625 / 0.389017, places=6)
            self.assertEqual((volume["n_files"], volume["total_files"]), (8, 8))
            self.assertEqual(len(record["rows"]), 1)
            self.assertEqual(record["rows"][0][0], "test")
            reduction = json.loads((directory / "reductions" / f"{identity}.json").read_text())
            self.assertEqual(reduction["identity"], identity)
            self.assertEqual(list(reduction["statistics"]), ["smf_z0", "sfrd"])
            self.assertFalse((self.store / "output" / key).exists())
        provenance = json.loads((self.store / "designs" / "test.json").read_text())
        self.assertEqual(
            {k: provenance[k] for k in ("seed", "set_index", "size")},
            {"seed": 20261124, "set_index": 0, "size": 2},
        )
        self.assertIn("scipy", provenance)
        self.assertIn("numpy", provenance)
        self.assertFalse((self.store / ".lock").exists())

    def test_the_manifest_lists_every_file_under_runs_and_designs(self):
        """One flat manifest in the line format ``shasum -a 256 -c`` reads, each digest the file's
        SHA-256."""
        self.assertEqual(self.command()[0], 0)
        lines = (self.store / "manifest.sha256").read_text().splitlines()
        listed = {}
        for line in lines:
            digest, _, relative = line.partition("  ")
            listed[relative] = digest
        expected = sorted(
            p.relative_to(self.store).as_posix()
            for top in ("runs", "designs")
            for p in (self.store / top).rglob("*")
            if p.is_file()
        )
        self.assertEqual(sorted(listed), expected)
        self.assertEqual([line.partition("  ")[2] for line in lines], expected)
        for relative, digest in listed.items():
            self.assertEqual(digest, sha256((self.store / relative).read_bytes()))

    def test_each_command_leaves_the_manifest_a_full_rebuild_writes(self):
        """After a normal run, a cleared partial run, a stored proposed set and a re-run key the
        manifest's bytes equal a full rebuild's. Known-bad: a record edited by hand after it was
        listed keeps its old line through a command that does not touch its key, and is corrected
        by the next that does; a key's directory archived by hand keeps its lines until a command
        touches the key (here: a record that cannot be read put back in its place), when the
        lines of its files gone disappear."""
        manifest = self.store / "manifest.sha256"
        spec = self.spec()
        self.assertEqual(self.command()[0], 0)
        self.assertEqual(manifest.read_bytes(), rebuilt_manifest(self.store))
        first, second = self.keys()
        (self.store / "runs" / first / "record.json").unlink()  # a partial run, cleared and run
        (self.store / "runs" / first / "junk").write_text("left by an interrupted run")
        self.assertEqual(self.command()[0], 0)
        self.assertEqual(manifest.read_bytes(), rebuilt_manifest(self.store))
        design = proposed_design(spec, "p", [FRESH_POINT], 1)
        store_designs_module.store_proposed_set(spec, "p", design, PROVENANCE, lambda _: None)
        self.assertEqual(manifest.read_bytes(), rebuilt_manifest(self.store))
        record = self.record(second)
        record["reductions"] = {}
        (self.store / "runs" / second / "record.json").write_text(json.dumps(record))
        shutil.rmtree(self.store / "runs" / second / "reductions")
        self.assertEqual(self.command(set_name="p")[0], 0)  # runs FRESH_POINT's key only
        self.assertNotEqual(manifest.read_bytes(), rebuilt_manifest(self.store))
        self.assertEqual(self.command()[0], 0)  # re-runs the second key
        self.assertEqual(len(self.record(second)["attempts"]), 2)
        self.assertEqual(manifest.read_bytes(), rebuilt_manifest(self.store))
        (self.store / "runs" / first).rename(self.base / "archived")
        self.assertEqual(self.command(set_name="p")[0], 0)  # reused: no key touched
        self.assertIn(f"runs/{first}/mimic.log", manifest.read_text())
        (self.store / "runs" / first).mkdir()
        (self.store / "runs" / first / "record.json").write_text("{")
        self.assertEqual(self.command()[0], 2)  # the unreadable record: a failed key, touched
        self.assertNotIn(f"runs/{first}/mimic.log", manifest.read_text())
        self.assertEqual(manifest.read_bytes(), rebuilt_manifest(self.store))

    def test_a_command_that_raises_after_its_runs_lists_them(self):
        """A ``report`` that raises on the final counts line: the command raises, and its
        manifest lists every key it ran, equal to a full rebuild."""

        def report(line):
            if line.startswith("reused "):
                raise RuntimeError("report failed")

        with self.assertRaises(RuntimeError):
            run_named_set(self.spec(), "test", workers=1, timeout_s=60.0, report=report)
        listed = (self.store / "manifest.sha256").read_text()
        self.assertEqual(len(self.keys()), 2)
        for key in self.keys():
            self.assertIn(f"runs/{key}/record.json", listed)
        self.assertEqual(listed.encode(), rebuilt_manifest(self.store))

    def test_a_report_raising_inside_the_pool_or_a_raising_worker_leaves_its_keys_listed(self):
        """A ``report`` that raises on a key's line inside the pool (both runs fail, so each has
        one), and then a worker that raises after writing its record: the manifest lists both
        keys and equals a full rebuild."""

        def report(line):
            if re.match(r"[0-9a-f]{64}: ", line):
                raise RuntimeError("report failed")

        self.mode("exit1")
        with self.assertRaises(RuntimeError):
            run_named_set(self.spec(), "test", workers=1, timeout_s=60.0, report=report)
        manifest = self.store / "manifest.sha256"
        for key in self.keys():
            self.assertIn(f"runs/{key}/record.json", manifest.read_text())
        self.assertEqual(manifest.read_bytes(), rebuilt_manifest(self.store))
        self.mode("")
        real = store_module.write_record

        def write_then_raise(store, record):
            real(store, record)
            raise RuntimeError("after the write")

        with mock.patch.object(store_module, "write_record", write_then_raise):
            status, out, _ = self.command("--retry-failed")
        self.assertEqual((status, out.count("error: RuntimeError")), (2, 2), out)
        self.assertEqual(manifest.read_bytes(), rebuilt_manifest(self.store))

    def test_a_signal_during_the_manifest_update_interrupts_the_command(self):
        """SIGINT delivered while the manifest is updated: the command exits 2 as interrupted."""
        real = store_files_module.StoreManifest

        class SignalledManifest(real):
            def update(inner, *args, **kwargs):
                os.kill(os.getpid(), signal.SIGINT)
                return super().update(*args, **kwargs)

        with (
            mock.patch.object(store_module, "StoreManifest", SignalledManifest),
            mock.patch.object(store_designs_module, "StoreManifest", SignalledManifest),
        ):
            status, out, _ = self.command()
        self.assertEqual((status, out.count("error: interrupted")), (2, 1), out)

    def test_a_file_that_cannot_be_read_is_left_out_counted_and_raises_nothing(self):
        """One file under a run key that cannot be read, in each shape: a command rebuilding the
        manifest in full (it was removed) while it runs the other key, an update touching the
        file's key, and a full rebuild each list every other file and report one count line; no
        key fails and nothing raises."""
        self.assertEqual(self.command()[0], 0)
        first, second = self.keys()
        bad = self.store / "runs" / first / "unreadable"
        shapes = {
            "a link loop": lambda: bad.symlink_to(bad.name),
            "a link below a regular file": lambda: bad.symlink_to("record.json/x"),
            "a dangling link": lambda: bad.symlink_to("missing"),
        }
        if os.geteuid() != 0:  # root reads a mode-0 file and scans a mode-0 directory
            shapes["mode 0"] = lambda: (bad.write_text("x"), bad.chmod(0))
            shapes["a mode-0 directory"] = lambda: (bad.mkdir(), (bad / "f").touch(), bad.chmod(0))
            shapes["a directory listed but not entered"] = lambda: (
                bad.mkdir(),
                (bad / "f").touch(),
                bad.chmod(0o644),
            )
        manifest = self.store / "manifest.sha256"
        count = "manifest: 1 files could not be read and are not listed"
        for shape, plant in shapes.items():
            with self.subTest(shape):
                plant()
                try:
                    (self.store / "runs" / second / "record.json").unlink(missing_ok=True)
                    manifest.unlink(missing_ok=True)
                    status, out, err = self.command()
                    self.assertEqual((status, out.count(count)), (0, 1), out + err)
                    self.assertNotIn("error:", out + err)
                    paths = sorted(
                        path.relative_to(self.store).as_posix()
                        for top in ("runs", "designs")
                        for path in (self.store / top).rglob("*")
                        if path != bad and path.is_file()
                    )
                    expected = "".join(
                        f"{sha256((self.store / p).read_bytes())}  {p}\n" for p in paths
                    )
                    self.assertEqual(manifest.read_text(), expected)
                    for writer in ("update", "write"):
                        reported = []
                        listing = store_files_module.StoreManifest(self.store)
                        listing.touch_run(first)
                        getattr(listing, writer)(report=reported.append)
                        self.assertEqual(
                            (reported, manifest.read_text()), ([count], expected), writer
                        )
                finally:  # the next shape starts clean, whatever this one did
                    if bad.is_dir() and not bad.is_symlink():
                        bad.chmod(0o700)
                        shutil.rmtree(bad)
                    else:
                        bad.unlink(missing_ok=True)

    def test_a_second_command_reuses_every_run(self):
        self.assertEqual(self.command()[0], 0)
        records = {key: self.record(key) for key in self.keys()}
        status, out, _ = self.command()
        self.assertEqual(status, 0)
        self.assertIn("reused 2, reduced from kept output 0, run 0, failed 0", out)
        self.assertEqual(self.runs_logged(), 2)
        self.assertEqual({key: self.record(key) for key in self.keys()}, records)

    def test_a_changed_reducer_set_reruns_under_the_same_key(self):
        """Renaming a statistic changes the reducer set, not the snapshots: same keys, a new
        attempt each (no kept output), both reductions present."""
        self.assertEqual(self.command()[0], 0)
        keys = self.keys()
        raw = yaml.safe_load(self.spec_path.read_text())
        raw["statistics"][1]["name"] = "sfrd_renamed"
        renamed = self.write_spec(raw, "renamed.yaml")
        status, out, _ = self.command(spec=renamed)
        self.assertEqual(status, 0, out)
        self.assertIn("reused 0, reduced from kept output 0, run 2, failed 0", out)
        self.assertIn("re-run: no kept output for the new reducer set", out)
        self.assertEqual(self.keys(), keys)
        self.assertEqual(self.runs_logged(), 4)
        for key in keys:
            record = self.record(key)
            self.assertEqual([a["status"] for a in record["attempts"]], ["verified", "verified"])
            self.assertEqual(len(record["reductions"]), 2)
            self.assertEqual(len(list((self.store / "runs" / key / "reductions").iterdir())), 2)

    def test_kept_output_is_reduced_for_a_new_reducer_set_without_a_run(self):
        status, out, _ = self.command("--keep", "2")
        self.assertEqual(status, 0, out)
        for key in self.keys():
            self.assertTrue((self.store / "output" / key / "model.hdf5").is_file())
            self.assertTrue(self.record(key)["output_kept"])
        raw = yaml.safe_load(self.spec_path.read_text())
        raw["statistics"][1]["name"] = "sfrd_renamed"
        status, out, _ = self.command(spec=self.write_spec(raw, "renamed.yaml"))
        self.assertEqual(status, 0, out)
        self.assertIn("reused 0, reduced from kept output 2, run 0, failed 0", out)
        self.assertEqual(self.runs_logged(), 2)
        for key in self.keys():
            record = self.record(key)
            self.assertEqual(len(record["attempts"]), 1)
            self.assertEqual(len(record["reductions"]), 2)
            # The stored keep marks still say keep, so the output stays.
            self.assertTrue(record["output_kept"])
            self.assertTrue((self.store / "output" / key).is_dir())
        manifest = (self.store / "manifest.sha256").read_bytes()
        self.assertEqual(manifest, rebuilt_manifest(self.store))

    def test_kept_output_reduced_under_a_command_not_marking_keep_is_then_deleted(self):
        """Raw output is deleted after each reduction unless a row of that command says keep:
        --keep 0 unmarks both rows, so the reduce-from-kept output is deleted afterwards."""
        self.assertEqual(self.command("--keep", "2")[0], 0)
        raw = yaml.safe_load(self.spec_path.read_text())
        raw["statistics"][1]["name"] = "sfrd_renamed"
        status, out, _ = self.command("--keep", "0", spec=self.write_spec(raw, "renamed.yaml"))
        self.assertEqual(status, 0, out)
        self.assertIn("reused 0, reduced from kept output 2, run 0, failed 0", out)
        for key in self.keys():
            record = self.record(key)
            self.assertEqual(len(record["reductions"]), 2)
            self.assertFalse(record["output_kept"])
            self.assertFalse((self.store / "output" / key).exists())
        # Neither key has kept output now, so a third reducer set re-runs both.
        raw["statistics"][1]["name"] = "sfrd_third"
        status, out, _ = self.command(spec=self.write_spec(raw, "third.yaml"))
        self.assertEqual(status, 0, out)
        self.assertIn("run 2", out)
        self.assertEqual(self.runs_logged(), 4)

    def test_keep_marks_the_first_rows_and_keeps_only_their_output(self):
        status, out, _ = self.command("--keep", "1")
        self.assertEqual(status, 0, out)
        design = parse_sobol_design(self.store / "designs" / "test.csv")
        self.assertEqual([row.keep for row in design.rows], [1, 0])
        keep_of = {row.row_id: row.keep for row in design.rows}
        for planned in self.planned():
            ((_, row_id),) = planned.rows
            kept = (self.store / "output" / planned.key).exists()
            self.assertEqual(kept, bool(keep_of[row_id]), row_id)
            self.assertEqual(self.record(planned.key)["output_kept"], kept)
        # Without --keep, the stored marks stand.
        self.assertEqual(self.command()[0], 0)
        design = parse_sobol_design(self.store / "designs" / "test.csv")
        self.assertEqual([row.keep for row in design.rows], [1, 0])

    def test_keep_on_a_run_already_reduced_and_deleted_has_no_effect_and_is_reported(self):
        self.assertEqual(self.command()[0], 0)
        status, out, _ = self.command("--keep", "2")
        self.assertEqual(status, 0)
        self.assertEqual(out.count("--keep has no effect"), 2)
        self.assertEqual(self.runs_logged(), 2)
        for key in self.keys():
            self.assertFalse((self.store / "output" / key).exists())

    def test_an_unverified_run_is_reported_rerun_once_then_failed(self):
        self.mode("unverified")
        status, out, _ = self.command()
        self.assertEqual(status, 2)
        self.assertIn("failed 2", out)
        self.assertIn("parameter_md5_checksum", out)
        for key in self.keys():
            record = self.record(key)
            self.assertEqual(record["status"], "unverified")
            self.assertFalse((self.store / "output" / key).exists())
            self.assertEqual(record["reductions"], {})
        # The next command reports each unverified key and re-runs it once; it fails again.
        status, out, _ = self.command()
        self.assertEqual(status, 2)
        self.assertEqual(self.runs_logged(), 4)
        self.assertEqual(out.count("previous attempt unverified"), 2)
        for key in self.keys():
            self.assertEqual(
                [a["status"] for a in self.record(key)["attempts"]], ["unverified", "failed"]
            )
        # Their latest attempts are failed now: the next command reports and skips them (exit 2,
        # no run); once Mimic behaves, --retry-failed re-runs them, the re-run verifies and the
        # record keeps every attempt.
        self.mode("")
        status, out, _ = self.command()
        self.assertEqual(status, 2, out)
        self.assertIn("run 0, failed 0, skipped failed 2", out)
        self.assertEqual(self.runs_logged(), 4)
        status, out, _ = self.command("--retry-failed")
        self.assertEqual(status, 0, out)
        for key in self.keys():
            self.assertEqual(
                [a["status"] for a in self.record(key)["attempts"]],
                ["unverified", "failed", "verified"],
            )

    def test_a_run_that_exits_1_is_a_failed_command(self):
        self.mode("exit1")
        status, out, _ = self.command()
        self.assertEqual(status, 2)
        self.assertIn("run 0, failed 2", out)
        self.assertIn("exit status 1", out)

    def test_a_run_past_its_timeout_is_killed_and_failed(self):
        self.enterContext(real_mimic())
        self.mode("sleep")
        started = time.monotonic()
        status, out, _ = self.command("--timeout-s", "1")
        self.assertLess(time.monotonic() - started, 30)
        self.assertEqual(status, 2)
        self.assertEqual(out.count("timed out after 1.0 s"), 2)
        for key in self.keys():
            self.assertEqual(self.record(key)["status"], "unverified")
            self.assertFalse((self.store / "output" / key).exists())

    def test_a_reduction_error_is_recorded_as_a_failed_run_and_exits_2(self):
        self.mode("bad_unit")
        status, out, _ = self.command()
        self.assertEqual(status, 2)
        self.assertIn("furlongs", out)
        for key in self.keys():
            record = self.record(key)
            self.assertEqual(record["status"], "failed")
            # The run verified; its output could not be reduced, so the run is failed.
            self.assertTrue(record["attempts"][-1]["verified"])
            self.assertEqual(len(record["reduction_failures"]), 1)
            self.assertEqual(record["reductions"], {})
            self.assertFalse(record["output_kept"])
            self.assertFalse((self.store / "output" / key).exists())

    def test_a_verified_run_whose_reduction_failed_keeps_its_output_when_its_row_says_keep(self):
        self.mode("bad_unit")
        status, _, _ = self.command("--keep", "1")
        self.assertEqual(status, 2)
        design = parse_sobol_design(self.store / "designs" / "test.csv")
        keep_of = {row.row_id: row.keep for row in design.rows}
        for planned in self.planned():
            ((_, row_id),) = planned.rows
            record = self.record(planned.key)
            self.assertEqual(record["status"], "failed")
            kept = bool(keep_of[row_id])
            self.assertEqual(record["output_kept"], kept)
            self.assertEqual((self.store / "output" / planned.key / "model.hdf5").is_file(), kept)

    def test_a_leftover_output_and_a_partial_run_directory_are_replaced(self):
        keys = [p.key for p in self.planned()]
        partial = self.store / "runs" / keys[0]
        partial.mkdir(parents=True)
        (partial / "junk").write_text("from an interrupted run")
        leftover = self.store / "output" / keys[1]
        leftover.mkdir(parents=True)
        (leftover / "junk").write_text("from an interrupted run")
        status, out, _ = self.command()
        self.assertEqual(status, 0, out)
        self.assertFalse((partial / "junk").exists())
        self.assertFalse(leftover.exists())
        self.assertEqual(self.runs_logged(), 2)


class TestStoreChecks(StoreCase):
    """The checks before and during a command, the lock, and the design's refusal."""

    def test_a_tree_file_changed_during_the_command_stops_it(self):
        self.mode("touch_tree")
        status, out, _ = self.command("--workers", "1")
        self.assertEqual(status, 2)
        self.assertIn("trees_063.0", out)
        self.assertIn("changed during the command", out)
        self.assertEqual(self.runs_logged(), 1)  # no run starts after the change
        statuses = [self.record(key)["status"] for key in self.keys()]
        self.assertEqual(statuses, ["failed"])

    def test_an_absent_tree_file_of_the_box_refuses_the_command_before_any_run(self):
        (self.root / "simulations/mini-millennium/snapshots/trees_063.5").unlink()
        status, _, err = self.command()
        self.assertEqual(status, 2)
        self.assertIn("trees_063.5", err)
        self.assertEqual(self.runs_logged(), 0)

    def test_a_commit_differing_for_the_same_executable_stops_the_command(self):
        raw = yaml.safe_load(self.spec_path.read_text())
        raw["design"]["sets"].append({"name": "other", "size": 2})
        spec = self.write_spec(raw, "two-sets.yaml")
        self.assertEqual(self.command(spec=spec)[0], 0)
        self.mode("commit=" + "1" * 40)
        status, out, _ = self.command(spec=spec, set_name="other")
        self.assertEqual(status, 2)
        self.assertIn("recorded git commit '" + "1" * 40, out)
        self.assertIn(FAKE_COMMIT, out)

    def test_the_lock_refuses_a_second_command_and_is_never_removed_by_it(self):
        self.store.mkdir(parents=True)
        with StoreLock(self.store) as lock:
            held = lock.path.read_text()
            status, _, err = self.command()
            self.assertEqual(status, 1)
            self.assertIn(str(self.store / ".lock"), err)
            self.assertIn(f"pid: {os.getpid()}", err)
            self.assertIn("remove the lock by hand", err)
            self.assertEqual(lock.path.read_text(), held)
        self.assertFalse((self.store / ".lock").exists())
        self.assertEqual(self.runs_logged(), 0)
        with self.assertRaises(StoreLockedError):
            (self.store / ".lock").write_text("host: elsewhere\npid: 1\n")
            StoreLock(self.store).__enter__()
        self.assertTrue((self.store / ".lock").exists())

    def test_the_lock_is_removed_when_the_command_is_interrupted(self):
        def interrupted(*args, **kwargs):
            raise KeyboardInterrupt

        with mock.patch.object(store_module, "_round_locked", interrupted):
            with self.assertRaises(KeyboardInterrupt):
                self.command()
        self.assertFalse((self.store / ".lock").exists())

    def test_sigint_stops_the_command_kills_its_runs_and_releases_the_lock(self):
        self.mode("sleep")

        def interrupt():
            deadline = time.monotonic() + 30
            while self.runs_logged() < 2 and time.monotonic() < deadline:
                time.sleep(0.05)
            time.sleep(0.2)
            os.kill(os.getpid(), signal.SIGINT)

        threading.Thread(target=interrupt, daemon=True).start()
        started = time.monotonic()
        status, out, _ = self.command()
        self.assertLess(time.monotonic() - started, 40)
        self.assertEqual(status, 2)
        self.assertIn("error: interrupted", out)
        self.assertFalse((self.store / ".lock").exists())
        listed = (self.store / "manifest.sha256").read_text()
        self.assertEqual(len(self.keys()), 2)
        for key in self.keys():
            self.assertEqual(self.record(key)["status"], "interrupted")
            self.assertIn(f"runs/{key}/record.json", listed)
        self.assertEqual(listed.encode(), rebuilt_manifest(self.store))
        self.assertIs(signal.getsignal(signal.SIGINT), signal.default_int_handler)

    def test_sigterm_stops_the_command_and_leaves_no_child_process(self):
        """Each ``./mimic`` (a shell that starts a background ``sleep``, then becomes ``sleep``)
        writes its PIDs; once both runs started, SIGTERM arrives. Known-bad control: every PID is
        alive just before the signal, so the probe can see a live process. Known-good: after the
        command, no PID is alive (each run's process group was terminated), the command exited 2
        as interrupted, the records say so and the handler is restored."""
        pids = self.root / "pids"
        pids.mkdir()
        executable = self.root / "mimic"
        executable.write_text(
            '#!/bin/sh\nsleep 60 &\necho $! > "pids/$$-child"\necho $$ > "pids/$$"\nexec sleep 60\n'
        )
        before: dict[int, bool] = {}

        def alive(pid: int) -> bool:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return False
            return True

        def written() -> list[int]:
            return [int(path.read_text()) for path in pids.iterdir() if path.read_text().strip()]

        def interrupt():
            deadline = time.monotonic() + 30
            while len(written()) < 4 and time.monotonic() < deadline:
                time.sleep(0.05)
            time.sleep(0.2)
            before.update({pid: alive(pid) for pid in written()})
            os.kill(os.getpid(), signal.SIGTERM)

        previous = signal.getsignal(signal.SIGTERM)
        threading.Thread(target=interrupt, daemon=True).start()
        started = time.monotonic()
        status, out, _ = self.command()
        self.assertLess(time.monotonic() - started, 40)
        self.assertEqual(len(before), 4, before)
        self.assertTrue(all(before.values()), before)
        deadline = time.monotonic() + 10
        while any(alive(pid) for pid in before) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual([pid for pid in before if alive(pid)], [])
        self.assertEqual(status, 2)
        self.assertIn("error: interrupted", out)
        self.assertFalse((self.store / ".lock").exists())
        for key in self.keys():
            self.assertEqual(self.record(key)["status"], "interrupted")
        self.assertIs(signal.getsignal(signal.SIGTERM), previous)

    def test_a_symlinked_executable_retargeted_during_the_command_stops_it(self):
        """``./mimic`` is a link to binary A. Known-good: A runs the fake Mimic, and the command
        succeeds (a link alone is not a change). Known-bad: A's run repoints the link at binary B,
        which has other bytes; the check after the run reads what is launched, not the target
        found at the start, so the command stops (exit 2) naming ``./mimic``."""
        executable = self.root / "mimic"
        executable.rename(self.root / "mimic-a")
        executable.symlink_to("mimic-a")
        status, out, err = self.command("--workers", "1")
        self.assertEqual(status, 0, out + err)
        self.assertNotIn("changed during the command", out + err)

        self.store = self.base / "store-retargeted"
        raw = raw_mini_spec()
        raw["store"] = str(self.store)
        spec = self.write_spec(raw, "retargeted.yaml")
        (self.root / "mimic-a").write_text("#!/bin/sh\nln -sf mimic-b mimic\nexit 1\n")
        (self.root / "mimic-b").write_text("#!/bin/sh\n# binary B\nexit 1\n")
        (self.root / "mimic-b").chmod(0o755)
        status, out, err = self.command("--workers", "1", spec=spec)
        self.assertEqual(status, 2, out + err)
        self.assertIn(f"{executable} changed during the command", out)
        self.assertEqual(len(self.keys()), 1)  # no run starts after the change
        self.assertEqual(self.record(self.keys()[0])["status"], "failed")

    def test_a_stored_design_that_differs_is_refused_with_exit_1(self):
        self.assertEqual(self.command()[0], 0)
        path = self.store / "designs" / "test.csv"
        lines = path.read_text().splitlines(keepends=True)
        cells = lines[1].split(",")
        cells[1] = repr(float(cells[1]) + 1e-12)
        lines[1] = ",".join(cells)
        path.write_text("".join(lines))
        status, _, err = self.command()
        self.assertEqual(status, 1)
        self.assertIn("differs from the one the spec builds", err)
        self.assertEqual(self.runs_logged(), 2)

    def test_a_changed_seed_is_refused_by_the_stored_design(self):
        self.assertEqual(self.command()[0], 0)
        raw = yaml.safe_load(self.spec_path.read_text())
        raw["design"]["seed"] += 1
        status, _, err = self.command(spec=self.write_spec(raw, "reseeded.yaml"))
        self.assertEqual(status, 1)
        self.assertIn("differs", err)

    def test_refused_inputs_exit_1(self):
        """A spec refused by the loader, refused parameter metadata and an unknown set."""
        raw = yaml.safe_load(self.spec_path.read_text())
        raw["unknown"] = 1
        status, _, err = self.command(spec=self.write_spec(raw, "bad.yaml"))
        self.assertEqual((status, "unknown" in err), (1, True))
        status, _, err = self.command(set_name="nonexistent")
        self.assertEqual((status, "nonexistent" in err), (1, True))
        ranges = self.root / "models" / "sage16" / "parameter_ranges.yaml"
        ranges.write_text(ranges.read_text().replace("scale: log", "scale: cubic", 1))
        status, _, err = self.command()
        self.assertEqual((status, "parameter_ranges.yaml" in err), (1, True))
        self.assertEqual(self.runs_logged(), 0)


class TestStoreRobustness(StoreCase):
    """Set names, a column collision through the command, the manifest under a concurrent
    removal, and the signal handlers around the lock."""

    def test_a_set_name_that_is_not_one_safe_path_component_is_refused(self):
        for name in ("../escape", "a/b", ".hidden", "..", "."):
            with self.subTest(name=name):
                raw = yaml.safe_load(self.spec_path.read_text())
                raw["design"]["sets"] = [{"name": name, "size": 2}]
                status, _, err = self.command(spec=self.write_spec(raw, "sets.yaml"), set_name=name)
                self.assertEqual(status, 1, err)
                self.assertIn("one path component", err)
        self.assertFalse((self.store / "escape.csv").exists())
        self.assertFalse((self.store / "designs" / "a").exists())
        self.assertEqual(self.runs_logged(), 0)

    def test_a_set_name_outside_the_pattern_is_refused_before_any_file_is_written(self):
        """A trailing newline, a control character, a non-ASCII or decomposed letter, a leading
        '_' and a 65th character are each refused with exit 1; the store is never created."""
        for name in ("test\n", "tab\there", "set\u00e9", "sete\u0301", "_lead", "a" * 65):
            with self.subTest(name=name):
                raw = yaml.safe_load(self.spec_path.read_text())
                raw["design"]["sets"] = [{"name": name, "size": 2}]
                self.assertEqual(
                    self.spec(self.write_spec(raw, "sets.yaml")).design.sets[0].name, name
                )
                status, _, err = self.command(spec=self.write_spec(raw, "sets.yaml"), set_name=name)
                self.assertEqual(status, 1, err)
                self.assertIn("one path component", err)
                self.assertIn(repr(name), err)
                self.assertFalse(self.store.exists())
        for name in ("test", "a" * 64, "set_1.v-2", "0"):
            with self.subTest(accepted=name):
                self.assertIsNotNone(SET_NAME_PATTERN.fullmatch(name))
        self.assertEqual(self.runs_logged(), 0)

    def test_a_version_differing_for_the_same_executable_stops_the_command(self):
        """The same commit with another version is a build mismatch too (exit 2)."""
        raw = yaml.safe_load(self.spec_path.read_text())
        raw["design"]["sets"].append({"name": "other", "size": 2})
        spec = self.write_spec(raw, "two-sets.yaml")
        self.assertEqual(self.command(spec=spec)[0], 0)
        self.mode("version=v9-other")
        status, out, _ = self.command(spec=spec, set_name="other")
        self.assertEqual(status, 2, out)
        self.assertIn(f"recorded git commit '{FAKE_COMMIT}' and version 'v9-other'", out)
        self.assertIn("'v0-fake'", out)

    def test_a_design_rebuilt_with_other_library_versions_is_recorded_once(self):
        """The ``rebuilt_with`` branch of store_design: an equal design rebuilt under another
        scipy version is reported and recorded once in the provenance, not refused."""
        self.assertEqual(self.command()[0], 0)
        provenance = self.store / "designs" / "test.json"
        built = json.loads(provenance.read_text())
        self.assertNotIn("rebuilt_with", built)
        with mock.patch.object(store_designs_module.scipy, "__version__", "0.0-test"):
            for _ in range(2):
                status, out, _ = self.command()
                self.assertEqual(status, 0, out)
                self.assertIn(
                    "design test: rebuilt with scipy 0.0-test, numpy "
                    f"{np.__version__} (built with scipy {built['scipy']}",
                    out,
                )
        recorded = json.loads(provenance.read_text())
        (entry,) = recorded["rebuilt_with"]
        self.assertEqual((entry["scipy"], entry["numpy"]), ("0.0-test", np.__version__))
        self.assertIn("utc", entry)
        self.assertEqual({k: v for k, v in recorded.items() if k != "rebuilt_with"}, built)

    def test_a_set_name_differing_only_in_case_from_a_stored_set_is_refused(self):
        """``Test`` beside a stored ``test`` would share designs/test.csv on a case-insensitive
        filesystem, so it is refused with exit 1 before any run."""
        raw = yaml.safe_load(self.spec_path.read_text())
        raw["design"]["sets"].append({"name": "Test", "size": 2})
        spec = self.write_spec(raw, "cases.yaml")
        self.assertEqual(self.command(spec=spec)[0], 0)
        status, _, err = self.command(spec=spec, set_name="Test")
        self.assertEqual(status, 1, err)
        self.assertIn("differs only in case from the stored set 'test'", err)
        self.assertEqual(
            sorted(p.name for p in (self.store / "designs").iterdir()), ["test.csv", "test.json"]
        )
        self.assertEqual(self.runs_logged(), 2)

    def test_a_non_ascii_digit_in_a_stored_substeps_cell_exits_1_naming_file_and_column(self):
        self.assertEqual(self.command()[0], 0)
        path = self.store / "designs" / "test.csv"
        lines = path.read_text().splitlines(keepends=True)
        column = lines[0].rstrip("\n").split(",").index("SubSteps")
        cells = lines[1].split(",")
        cells[column] = "1\u00b2"
        lines[1] = ",".join(cells)
        path.write_text("".join(lines))
        status, _, err = self.command()
        self.assertEqual(status, 1, err)
        self.assertIn(f"{path}:2: SubSteps", err)
        self.assertEqual(self.runs_logged(), 2)

    def test_a_halted_runner_leaves_kept_output_and_its_record_untouched(self):
        """A halt (a signal or a fatal check) before a key is reduced from kept output fails the
        key as not run: no reduction, no deletion, no record change."""
        self.assertEqual(self.command("--keep", "2")[0], 0)
        before = {
            key: (
                (self.store / "runs" / key / "record.json").read_bytes(),
                sorted(p.name for p in (self.store / "output" / key).iterdir()),
            )
            for key in self.keys()
        }
        original = store_module.StoreCommand.process

        def halted(command, planned):
            command.runner.halt("halted for the test", kill=False)
            return original(command, planned)

        raw = yaml.safe_load(self.spec_path.read_text())
        raw["statistics"][1]["name"] = "sfrd_renamed"
        renamed = self.write_spec(raw, "renamed.yaml")
        with mock.patch.object(store_module.StoreCommand, "process", halted):
            status, out, _ = self.command(spec=renamed)
        self.assertEqual(status, 2, out)
        self.assertIn("not run: halted for the test", out)
        for key, (record, files) in before.items():
            self.assertEqual((self.store / "runs" / key / "record.json").read_bytes(), record)
            self.assertEqual(sorted(p.name for p in (self.store / "output" / key).iterdir()), files)
            self.assertEqual(len(list((self.store / "runs" / key / "reductions").iterdir())), 1)
        self.assertEqual(self.runs_logged(), 2)

    def test_a_lock_whose_content_cannot_be_written_is_removed(self):
        """A failure writing the lock's content, or wrapping its descriptor, removes the lock it
        created and closes the descriptor before the error is raised."""
        self.store.mkdir(parents=True)
        real_fdopen = os.fdopen
        opened = []

        class Unwritable:
            def __init__(self, handle):
                self.handle = handle

            def __enter__(self):
                return self

            def __exit__(self, *exc_info):
                self.handle.close()

            def write(self, text):
                raise OSError(28, "No space left on device")

        def unwritable(descriptor, *args, **kwargs):
            opened.append(descriptor)
            return Unwritable(real_fdopen(descriptor, *args, **kwargs))

        def unwrappable(descriptor, *args, **kwargs):
            opened.append(descriptor)
            raise OSError(24, "Too many open files")

        for fdopen in (unwritable, unwrappable):
            with self.subTest(fdopen=fdopen.__name__):
                opened.clear()
                with mock.patch.object(store_files_module.os, "fdopen", fdopen):
                    with self.assertRaises(OSError):
                        StoreLock(self.store).__enter__()
                self.assertFalse((self.store / ".lock").exists())
                (descriptor,) = opened
                with self.assertRaises(OSError):
                    os.fstat(descriptor)
        with StoreLock(self.store):
            self.assertTrue((self.store / ".lock").exists())
        self.assertFalse((self.store / ".lock").exists())

    def test_a_column_collision_exits_1_through_the_command(self):
        raw = yaml.safe_load(self.spec_path.read_text())
        raw["inert_control"]["name"] = "row_id"
        status, _, err = self.command(spec=self.write_spec(raw, "collide.yaml"))
        self.assertEqual(status, 1)
        self.assertIn("row_id", err)
        self.assertFalse((self.store / "designs" / "test.csv").exists())

    def test_the_manifest_skips_a_file_removed_while_it_is_written(self):
        self.assertEqual(self.command()[0], 0)
        key = self.keys()[0]
        gone = self.store / "runs" / key / "mimic.log"
        original = Path.read_bytes

        def read_bytes(path):
            if path == gone:
                raise FileNotFoundError(str(path))
            return original(path)

        manifest = store_files_module.StoreManifest(self.store)
        with mock.patch.object(Path, "read_bytes", read_bytes):
            manifest.write()
        listed = (self.store / "manifest.sha256").read_text()
        self.assertNotIn(f"runs/{key}/mimic.log", listed)
        self.assertIn(f"runs/{key}/record.json", listed)

    def test_the_signal_handlers_are_installed_before_the_lock_and_restored_after_it(self):
        seen = []
        real = store_files_module.StoreLock

        class RecordingLock(real):
            def __enter__(self):
                seen.append(("enter", signal.getsignal(signal.SIGINT)))
                return super().__enter__()

            def __exit__(self, *exc_info):
                super().__exit__(*exc_info)
                seen.append(("exit", signal.getsignal(signal.SIGINT)))

        before = signal.getsignal(signal.SIGINT)
        with (
            mock.patch.object(store_module, "StoreLock", RecordingLock),
            mock.patch.object(store_designs_module, "StoreLock", RecordingLock),
        ):
            self.assertEqual(self.command()[0], 0)
        self.assertEqual([event for event, _ in seen], ["enter", "exit"])
        for _, handler in seen:
            self.assertIsNot(handler, before)
            self.assertTrue(callable(handler))
        self.assertIs(signal.getsignal(signal.SIGINT), before)


class TestManifestUpdate(unittest.TestCase):
    """What :meth:`StoreManifest.update` inspects, on synthetic stores, and when it rebuilds."""

    def setUp(self):
        self.base = tmp_path(self)

    @staticmethod
    def inspections(call, **options) -> int:
        """The ``Path.stat`` and ``Path.read_bytes`` calls ``call(**options)`` makes."""
        count = 0

        def counting(real):
            def wrapper(path, *args, **kwargs):
                nonlocal count
                count += 1
                return real(path, *args, **kwargs)

            return wrapper

        with mock.patch.object(Path, "stat", counting(Path.stat)):
            with mock.patch.object(Path, "read_bytes", counting(Path.read_bytes)):
                call(**options)
        return count

    def test_a_one_key_update_inspects_as_much_on_twice_the_keys(self):
        """An update touching one key (its record rewritten) makes as many inspections on a store
        of 40 keys as on one of 20, and writes what a full rebuild does. Known-bad: a full
        rebuild makes more on the larger store."""
        updates, writes = [], []
        for count in (20, 40):
            store = self.base / str(count)
            keys = write_synthetic_store(store, count)
            store_files_module.StoreManifest(store).write()
            (store / "runs" / keys[0] / "record.json").write_text("rewritten\n")
            manifest = store_files_module.StoreManifest(store)
            manifest.touch_run(keys[0])
            updates.append(self.inspections(manifest.update, designs=True))
            self.assertEqual((store / "manifest.sha256").read_bytes(), rebuilt_manifest(store))
            writes.append(self.inspections(store_files_module.StoreManifest(store).write))
        self.assertEqual(updates[0], updates[1])
        self.assertGreater(writes[1], writes[0])

    def test_an_absent_or_malformed_manifest_is_rebuilt_in_full(self):
        """An absent manifest, a digest that is not 64 hex digits, a line without its two spaces,
        a path given twice, no final newline, or bytes that are not UTF-8: an update touching no
        key makes a full rebuild's inspections (and its one read of the manifest) and writes its
        bytes. A well-formed manifest is not rebuilt."""
        store = self.base / "store"
        write_synthetic_store(store, 3)
        manifest = store / "manifest.sha256"
        store_files_module.StoreManifest(store).write()
        full = manifest.read_bytes()
        rebuild = self.inspections(store_files_module.StoreManifest(store).write)
        cases = {
            "absent": None,
            "a bad digest": b"g" * 64 + full[64:],
            "no two spaces": full.replace(b"  ", b" ", 1),
            "a path given twice": full + full.split(b"\n")[0] + b"\n",
            "no final newline": full[:-1],
            "not UTF-8": b"\xff" + full,
            "empty": b"",
            "an absolute path": full + b"0" * 64 + b"  /runs/k/record.json\n",
            "a parent component": full + b"0" * 64 + b"  runs/../designs/s.csv\n",
            "a hidden name": full + b"0" * 64 + b"  runs/k/.record.json.tmp\n",
            "a NUL byte": full + b"0" * 64 + b"  runs/k/a\0b\n",
        }
        for case, text in cases.items():
            with self.subTest(case):
                if text is None:
                    manifest.unlink()
                else:
                    manifest.write_bytes(text)
                calls = self.inspections(store_files_module.StoreManifest(store).update)
                self.assertEqual((calls, manifest.read_bytes()), (rebuild + 1, full))
        calls = self.inspections(store_files_module.StoreManifest(store).update)
        self.assertLess(calls, rebuild)

    def test_a_linked_run_directory_is_walked_alike_by_update_and_write(self):
        """A run key's directory that is a link to a directory is neither listed nor entered by
        a full rebuild, and an update touching that key agrees."""
        store = self.base / "store"
        write_synthetic_store(store, 2)
        elsewhere = self.base / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "record.json").write_text("{}")
        (store / "runs" / "linked").symlink_to(elsewhere)
        manifest = store / "manifest.sha256"
        store_files_module.StoreManifest(store).write()
        full = manifest.read_bytes()
        self.assertNotIn(b"runs/linked", full)
        update = store_files_module.StoreManifest(store)
        update.touch_run("linked")
        update.update()
        self.assertEqual(manifest.read_bytes(), full)

    def test_a_raising_report_comes_after_the_manifest_is_written(self):
        """An unreadable file, a record rewritten beside it and a ``report`` that raises: the
        exception propagates, and the manifest is already written as a full rebuild writes it,
        by an incremental ``update`` (a valid manifest before) and by ``write`` (none before)."""
        store = self.base / "store"
        keys = write_synthetic_store(store, 2)
        manifest = store / "manifest.sha256"
        store_files_module.StoreManifest(store).write()
        loop = store / "runs" / keys[0] / "loop"
        loop.symlink_to(loop.name)

        def report(_):
            raise RuntimeError("report failed")

        for writer in ("update", "write"):
            if writer == "write":
                manifest.unlink()
            (store / "runs" / keys[0] / "record.json").write_text(writer)
            listing = store_files_module.StoreManifest(store)
            listing.touch_run(keys[0])
            with self.assertRaises(RuntimeError):
                getattr(listing, writer)(report=report)
            self.assertEqual(manifest.read_bytes(), rebuilt_manifest(store), writer)


class TestInputsHash(StoreCase):
    """``inputs_sha256``: the tree files' and scale-factor list's bytes in the key; the cache."""

    TREES = [f"trees_063.{n}" for n in range(8)]
    """The box's tree files in the fake root, files 0-7 as simulation_info.yaml names them."""

    def tree(self, name: str) -> Path:
        return self.root / "simulations" / "mini-millennium" / "snapshots" / name

    def a_list(self) -> Path:
        return self.root / "simulations" / "mini-millennium" / "mini-millennium.a_list"

    def test_inputs_sha256_is_worked_out_from_the_tree_files_and_the_scale_factor_list(self):
        """Known-good: trees_063.1 holds b"one" and trees_063.6 b"six" (distinct bytes, so a
        file paired with another file's digest fails); the other six are empty, each SHA-256
        that of b"" (e3b0c442...). The document {"scale_factors": SHA-256 of the a_list bytes,
        "tree_files": {name: its own digest}} in canonical JSON (sorted keys, no spaces) is hashed
        again. Every key carries it."""
        contents = {name: b"" for name in self.TREES}
        contents.update({"trees_063.1": b"one", "trees_063.6": b"six"})
        for name, data in contents.items():
            self.tree(name).write_bytes(data)
        empty = sha256(b"")
        self.assertEqual(empty[:8], "e3b0c442")
        self.assertEqual(len({sha256(data) for data in contents.values()}), 3)
        document = {
            "scale_factors": sha256(self.a_list().read_bytes()),
            "tree_files": {name: sha256(data) for name, data in contents.items()},
        }
        expected = sha256(json.dumps(document, sort_keys=True, separators=(",", ":")).encode())
        inputs = store_inputs_module.prepare_inputs(self.spec())
        self.assertEqual(dict(inputs.tree_sha256), document["tree_files"])
        self.assertEqual(inputs.inputs_sha256, expected)
        # Known-bad: the two non-empty files' digests swapped give another digest.
        swapped = dict(document["tree_files"])
        swapped["trees_063.1"], swapped["trees_063.6"] = (
            swapped["trees_063.6"],
            swapped["trees_063.1"],
        )
        self.assertNotEqual(
            store_inputs_module.inputs_digest(swapped, document["scale_factors"]), expected
        )
        self.assertEqual(
            store_inputs_module.inputs_digest(document["tree_files"], document["scale_factors"]),
            expected,
        )
        for planned in self.planned():
            self.assertEqual(planned.fields["inputs_sha256"], expected)
        # Without a cache path, nothing is written.
        self.assertFalse(self.store.exists())

    def test_a_tree_file_replaced_between_commands_changes_every_key(self):
        """Known-bad: one tree file's bytes changed between commands re-keys every run, so both
        rows run again under new keys; the old records stay."""
        self.assertEqual(self.command()[0], 0)
        before = self.keys()
        self.tree("trees_063.3").write_bytes(b"replaced")
        status, out, _ = self.command()
        self.assertEqual(status, 0, out)
        self.assertIn("reused 0, reduced from kept output 0, run 2", out)
        after = sorted(set(self.keys()) - set(before))
        self.assertEqual(len(after), 2)
        self.assertEqual(len(self.keys()), 4)
        digests = {self.record(key)["key_fields"]["inputs_sha256"] for key in after}
        self.assertEqual(len(digests), 1)
        self.assertNotIn(
            digests.pop(), {self.record(k)["key_fields"]["inputs_sha256"] for k in before}
        )

    def test_an_absent_tree_file_is_refused_naming_the_type_and_the_files(self):
        """Known-bad: trees_063.3 absent; the refusal names lhalo_binary and the box's range."""
        self.tree("trees_063.3").unlink()
        with self.assertRaisesRegex(
            store_files_module.StoreError,
            r"trees_063\.3: 1 of the 8 tree files the runs read \(lhalo_binary files 0-7\) are "
            r"absent$",
        ):
            store_inputs_module.prepare_inputs(self.spec())

    def test_a_changed_scale_factor_list_changes_every_key(self):
        """A comment appended to the scale-factor list (the loader skips it, the bytes differ)."""
        self.assertEqual(self.command()[0], 0)
        before = self.keys()
        self.a_list().write_text(self.a_list().read_text() + "# appended\n")
        status, out, _ = self.command()
        self.assertEqual(status, 0, out)
        self.assertIn("run 2", out)
        self.assertEqual(len(set(self.keys()) - set(before)), 2)

    def test_the_cache_holds_each_tree_file_by_path_size_and_mtime_outside_the_manifest(self):
        self.assertEqual(self.command()[0], 0)
        cache = json.loads((self.store / INPUTS_HASH_CACHE).read_text())
        self.assertEqual(cache["version"], 1)
        expected = {}
        for name in self.TREES:
            status = self.tree(name).stat()
            expected[str(self.tree(name).resolve())] = {
                "size": status.st_size,
                "mtime_ns": status.st_mtime_ns,
                "sha256": sha256(b""),
            }
        self.assertEqual(cache["files"], expected)
        self.assertNotIn(INPUTS_HASH_CACHE, (self.store / "manifest.sha256").read_text())
        self.assertEqual([p.name for p in self.store.glob(".*.tmp")], [])

    def test_a_corrupt_or_unreadable_cache_is_ignored_and_rebuilt(self):
        self.assertEqual(self.command()[0], 0)
        cache = self.store / INPUTS_HASH_CACHE
        good = json.loads(cache.read_text())
        for corrupt in ("{not json", json.dumps({"version": 99, "files": {}}), "[]"):
            with self.subTest(corrupt=corrupt):
                cache.write_text(corrupt)
                status, out, _ = self.command()
                self.assertEqual(status, 0, out)
                self.assertIn("reused 2", out)
                self.assertEqual(json.loads(cache.read_text()), good)
        # A malformed entry is dropped and its file hashed again, not trusted.
        bad = json.loads(json.dumps(good))
        first = next(iter(bad["files"]))
        bad["files"][first]["sha256"] = "not a digest"
        cache.write_text(json.dumps(bad))
        status, out, _ = self.command()
        self.assertEqual((status, "reused 2" in out), (0, True), out)
        self.assertEqual(json.loads(cache.read_text()), good)

    def test_a_cache_that_cannot_be_written_does_not_stop_the_command(self):
        """A directory where the cache file should be: the write fails, its temporary file is
        removed, and the command runs on the hashes it computed (exit 0), as a second does."""
        self.store.mkdir(parents=True)
        (self.store / INPUTS_HASH_CACHE).mkdir()
        expected = store_inputs_module.prepare_inputs(self.spec()).inputs_sha256
        for runs in ("run 2", "reused 2"):
            status, out, err = self.command()
            self.assertEqual(status, 0, out + err)
            self.assertIn(runs, out)
            self.assertNotIn("error", out + err)
            self.assertTrue((self.store / INPUTS_HASH_CACHE).is_dir())
            self.assertEqual([p.name for p in self.store.glob(".*.tmp")], [])
        for key in self.keys():
            self.assertEqual(self.record(key)["key_fields"]["inputs_sha256"], expected)

    def test_a_same_size_same_mtime_replacement_is_the_caches_documented_blind_spot(self):
        """The trade-off store.py documents: a replacement keeping size and mtime is not read
        again, so the cached digest stands; without the cache the bytes are hashed and differ."""
        tree = self.tree("trees_063.0")
        tree.write_bytes(b"a")
        self.assertEqual(self.command()[0], 0)
        cached = store_inputs_module.prepare_inputs(self.spec(), self.store / INPUTS_HASH_CACHE)
        status = tree.stat()
        tree.write_bytes(b"b")
        os.utime(tree, ns=(status.st_atime_ns, status.st_mtime_ns))
        status, out, _ = self.command()
        self.assertEqual(status, 0, out)
        self.assertIn("reused 2", out)
        self.assertEqual(
            store_inputs_module.prepare_inputs(
                self.spec(), self.store / INPUTS_HASH_CACHE
            ).inputs_sha256,
            cached.inputs_sha256,
        )
        self.assertNotEqual(
            store_inputs_module.prepare_inputs(self.spec()).inputs_sha256, cached.inputs_sha256
        )


class TestHorizontalInputs(StoreCase):
    """``inputs_sha256`` of a ``horizontal_hdf5`` dataset: the snapshot files its reader opens,
    hashed through the cache and checked as the per-file trees are (the refusal of every tree type
    the bench cannot name is :class:`TestTreeTypeRefusals`). The simulation is pointed at a copy of
    the committed fixture after the spec is loaded (:func:`common.use_horizontal_fixture`), so the
    spec keeps its own snapshots."""

    SNAPSHOTS = [f"snapshot_{n:03d}.h5" for n in range(5)]
    """The fixture's snapshot files: one per scale factor of its five-line list."""

    def setUp(self):
        super().setUp()
        self.loaded = self.spec()
        self.trees = use_horizontal_fixture(self.root, "mini-millennium")

    def test_the_snapshot_files_are_named_and_hashed_and_forests_h5_is_not(self):
        """Known-good: the five snapshot files, each by its own bytes' SHA-256, with the fixture's
        scale-factor list, give ``inputs_sha256``; the cache holds the five files and nothing
        else, and a second read takes every digest from it."""
        cache = self.base / INPUTS_HASH_CACHE
        inputs = store_inputs_module.prepare_inputs(self.loaded, cache)
        self.assertEqual(inputs.tree_directory, self.trees)
        self.assertEqual(list(inputs.trees["files"]), self.SNAPSHOTS)
        digests = {name: sha256((self.trees / name).read_bytes()) for name in self.SNAPSHOTS}
        self.assertEqual(dict(inputs.tree_sha256), digests)
        a_list = sha256((self.trees / "worked_graph.a_list").read_bytes())
        self.assertEqual(inputs.files["scale_factors"]["sha256"], a_list)
        document = {"scale_factors": a_list, "tree_files": digests}
        expected = sha256(json.dumps(document, sort_keys=True, separators=(",", ":")).encode())
        self.assertEqual(inputs.inputs_sha256, expected)
        cached = json.loads(cache.read_text())["files"]
        self.assertEqual(
            sorted(cached), sorted(str((self.trees / name).resolve()) for name in self.SNAPSHOTS)
        )
        with mock.patch.object(
            store_inputs_module, "_sha256_file", side_effect=AssertionError("read")
        ):
            again = store_inputs_module.prepare_inputs(self.loaded, cache)
        self.assertEqual(again.inputs_sha256, expected)

    def test_a_changed_snapshot_file_changes_inputs_sha256(self):
        """Known-bad: one byte appended to snapshot_002.h5 gives another ``inputs_sha256``, and
        the tree-file check names the file when it changes after the inputs were read."""
        before = store_inputs_module.prepare_inputs(self.loaded)
        snapshot = self.trees / "snapshot_002.h5"
        snapshot.write_bytes(snapshot.read_bytes() + b"\0")
        self.assertEqual(store_inputs_module.changed_store_inputs(before), [str(snapshot)])
        after = store_inputs_module.prepare_inputs(self.loaded)
        self.assertNotEqual(after.inputs_sha256, before.inputs_sha256)
        self.assertNotEqual(
            after.tree_sha256["snapshot_002.h5"], before.tree_sha256["snapshot_002.h5"]
        )

    def test_a_changed_forests_h5_does_not_change_inputs_sha256(self):
        """Known-good: the reader never opens forests.h5, so changing it changes neither
        ``inputs_sha256`` nor the tree-file check."""
        before = store_inputs_module.prepare_inputs(self.loaded)
        forests = self.trees / "forests.h5"
        forests.write_bytes(forests.read_bytes() + b"\0")
        self.assertEqual(store_inputs_module.changed_store_inputs(before), [])
        self.assertEqual(
            store_inputs_module.prepare_inputs(self.loaded).inputs_sha256, before.inputs_sha256
        )

    def test_an_absent_snapshot_file_is_refused(self):
        """Known-bad: the reader would stop at a missing snapshot file; the store refuses first."""
        (self.trees / "snapshot_004.h5").unlink()
        with self.assertRaisesRegex(
            store_files_module.StoreError,
            r"snapshot_004\.h5: 1 of the 5 tree files the runs read \(horizontal_hdf5\) are absent",
        ):
            store_inputs_module.prepare_inputs(self.loaded)


class TestTreeTypeRefusals(StoreCase):
    """A tree type whose files the bench cannot name stops ``run`` with exit 1 (R1)."""

    def test_a_consistent_trees_or_unknown_tree_type_is_refused_with_exit_1(self):
        """Known-bad: ``run`` on a consistent-trees type, lhalo_hdf5 or an unknown type prints
        ``error: <message>`` naming the type and exits 1, before any run. Known-good: the
        simulation's own lhalo_binary runs (exit 0)."""
        info = self.root / "simulations" / "mini-millennium" / "simulation_info.yaml"
        text = info.read_text()
        self.assertIn("tree_type: lhalo_binary", text)
        for tree_type in ("consistent_trees_ascii", "consistent_trees_hdf5", "lhalo_hdf5", "foo"):
            with self.subTest(tree_type=tree_type):
                info.write_text(text.replace("tree_type: lhalo_binary", f"tree_type: {tree_type}"))
                status, out, err = self.command()
                self.assertEqual(status, 1, out + err)
                self.assertRegex(
                    err, rf"^error: input\.tree_type '{tree_type}': the bench cannot name"
                )
                self.assertNotIn("Traceback", err)
                self.assertEqual(self.runs_logged(), 0)
        info.write_text(text)
        status, out, err = self.command()
        self.assertEqual(status, 0, out + err)
        self.assertEqual(self.runs_logged(), 2)


class TestMalformedRecords(StoreCase):
    """R13: a readable record whose attempts cannot be read is a failed key, named, at every read
    of the run command: never re-run (with or without --retry-failed), its record byte-unchanged,
    the command exiting 2. A record that cannot be read at all is another failed key
    (TestUnreadableRecords); only an absent one is a partial run, cleared and run
    (test_a_leftover_output_and_a_partial_run_directory_are_replaced)."""

    def test_known_bad_each_shape_is_a_failed_key_never_rerun(self):
        status, out, _ = self.command()
        self.assertEqual(status, 0, out)  # the known-good: both keys run and verified
        bad, good = self.keys()
        path = self.store / "runs" / bad / "record.json"
        original = path.read_bytes()
        runs = self.runs_logged()
        for shape in MALFORMED_ATTEMPTS:
            written = malform_record(self.store, bad, shape)
            for extra in ((), ("--retry-failed",)):
                with self.subTest(shape=shape, extra=extra):
                    status, out, err = self.command(*extra)
                    self.assertEqual(status, 2, out + err)
                    self.assertIn(f"{bad}: {MALFORMED_RECORD}: {path} (", out)
                    self.assertIn(f"archive {path.parent} by hand", out)
                    self.assertIn("reused 1, reduced from kept output 0, run 0, failed 1", out)
                    self.assertNotIn("internal error", err)
                    self.assertEqual(path.read_bytes(), written)
                    self.assertEqual(self.runs_logged(), runs)
                    self.assertEqual(self.record(good)["attempts"][-1]["status"], "verified")
        path.write_bytes(original)
        status, out, _ = self.command()
        self.assertEqual(status, 0, out)
        self.assertIn("reused 2", out)

    def test_known_bad_the_scan_of_every_record_survives_a_malformed_one(self):
        """A malformed record of a key the command does not plan (another set's) is skipped by
        the executor's scan of every record (its builds not trusted), never a crash: the set's
        own keys run, then are reused; the stranger's record is left byte-unchanged."""
        stranger = "e" * 64
        (self.store / "runs" / stranger).mkdir(parents=True)
        record = {"key": stranger, "key_fields": {}, "rows": [], "attempts": ["verified"]}
        path = self.store / "runs" / stranger / "record.json"
        path.write_text(json.dumps(record))
        written = path.read_bytes()
        status, out, err = self.command()
        self.assertEqual(status, 0, out + err)
        self.assertIn("run 2, failed 0", out)
        status, out, err = self.command()
        self.assertEqual(status, 0, out + err)
        self.assertIn("reused 2", out)
        self.assertEqual(path.read_bytes(), written)

    def test_the_store_readers_agree_on_every_shape(self):
        """attempts_problem names each shape; latest_status, failed_here and _run_passed read a
        malformed record without raising: no status, a failure here, not passed."""
        for shape, attempts in MALFORMED_ATTEMPTS.items():
            record = {"key": "k"} if shape == "missing" else {"key": "k", "attempts": attempts}
            with self.subTest(shape=shape):
                self.assertIsNotNone(store_inputs_module.attempts_problem(record))
                self.assertIsNone(store_module.latest_status(record))
                self.assertFalse(store_module.StoreCommand._run_passed(record))
                command = mock.Mock(identity="i")
                self.assertTrue(store_module.StoreCommand.failed_here(command, record))
        good = {"attempts": [{"status": "verified", "failures": []}]}
        self.assertIsNone(store_inputs_module.attempts_problem(good))
        self.assertEqual(store_module.latest_status(good), "verified")


class TestUnreadableRecords(InProcessStoreCase):
    """A ``record.json`` that exists but cannot be read is a failed key, named, never re-run (with
    or without --retry-failed), the key's directory unchanged, the command exiting 2: only a
    confirmed-absent record is a partial run, cleared and run."""

    SHAPES = ("truncated", "not an object", "another key's", "a directory", "a dangling link")

    def put(self, path: Path, key: str, shape: str) -> None:
        """Replace ``path`` with a record of ``shape``."""
        if path.is_symlink() or path.is_file():
            path.unlink()
        elif path.is_dir():
            path.rmdir()
        if shape == "truncated":
            path.write_text('{"key": "' + key + '", "attempts": [{"status": "ver')
        elif shape == "not an object":
            path.write_text("[1, 2, 3]")
        elif shape == "another key's":
            path.write_text(json.dumps({"key": "f" * 64, "attempts": []}))
        elif shape == "a directory":
            path.mkdir()
        else:
            path.symlink_to(path.parent / "absent-target.json")

    @staticmethod
    def snapshot(directory: Path) -> dict[str, bytes | None]:
        """Every path under ``directory`` with its bytes: a link by its target, a directory None."""
        found: dict[str, bytes | None] = {}
        for path in sorted(directory.rglob("*")):
            name = str(path.relative_to(directory))
            if path.is_symlink():
                found[name] = os.readlink(path).encode()
            else:
                found[name] = None if path.is_dir() else path.read_bytes()
        return found

    def test_known_bad_each_shape_is_a_failed_key_never_rerun_or_deleted(self):
        status, out, _ = self.command()
        self.assertEqual(status, 0, out)
        bad, good = self.keys()
        directory = self.store / "runs" / bad
        path = directory / "record.json"
        original = path.read_bytes()
        runs = self.runs_logged()
        for shape in self.SHAPES:
            self.put(path, bad, shape)
            before = self.snapshot(directory)
            for extra in ((), ("--retry-failed",)):
                with self.subTest(shape=shape, extra=extra):
                    status, out, err = self.command(*extra)
                    self.assertEqual(status, 2, out + err)
                    self.assertIn(f"{bad}: {UNREADABLE_RECORD}: {path} (", out)
                    self.assertIn(f"archive {directory} by hand", out)
                    self.assertIn("reused 1, reduced from kept output 0, run 0, failed 1", out)
                    self.assertNotIn("internal error", err)
                    self.assertEqual(self.snapshot(directory), before)
                    self.assertEqual(self.runs_logged(), runs)
                    self.assertEqual(self.record(good)["attempts"][-1]["status"], "verified")
                    self.assertIsNone(store_module.read_record(self.store, bad))
        self.put(path, bad, "a directory")
        path.rmdir()
        path.write_bytes(original)
        status, out, _ = self.command()
        self.assertEqual(status, 0, out)
        self.assertIn("reused 2", out)

    @contextlib.contextmanager
    def failed_lookup(self, key: str, *, enabled: bool = True):
        """Make looking up the key's ``record.json`` fail with EIO (the file stays on disk)."""
        real = Path.lstat

        def failing(path, *args, **kwargs):
            if enabled and path.name == "record.json" and path.parent.name == key:
                raise OSError(errno.EIO, "Input/output error")
            return real(path, *args, **kwargs)

        with mock.patch.object(Path, "lstat", failing):
            yield

    @contextlib.contextmanager
    def failed_read(self, key: str, failing: int):
        """Fail the ``failing``-th read of the key's ``record.json`` with EMFILE; yield the list
        of paths whose read was failed. A command reads it first in the executor's whole-store
        scan (:class:`~mimic_bench.store.StoreCommand`'s construction), then once in its one
        lookup of each planned key (:meth:`~mimic_bench.store.StoreCommand.classify`)."""
        real = Path.read_text
        reads, raised = [], []

        def read_text(path, *args, **kwargs):
            if path.name == "record.json" and path.parent.name == key:
                reads.append(path)
                if len(reads) == failing:
                    raised.append(path)
                    raise OSError(errno.EMFILE, "Too many open files")
            return real(path, *args, **kwargs)

        with mock.patch.object(Path, "read_text", read_text):
            yield raised

    def test_run_does_not_delete_a_directory_whose_record_exists(self):
        """Through ``process``, after the command's one lookup: an unreadable record (truncated,
        or a lookup that fails) is a failed key and an intact one is reused; each leaves the
        directory byte-unchanged and starts no run."""
        self.command()
        bad = self.keys()[0]
        directory = self.store / "runs" / bad
        path = directory / "record.json"
        intact = path.read_bytes()
        planned = next(p for p in self.planned() if p.key == bad)
        spec = self.spec()
        inputs = store_inputs_module.prepare_inputs(spec)
        identity = reducer_set_identity(spec, inputs.helpers)
        runner = mock.Mock(reason=None)
        runner.start.side_effect = AssertionError("a run must not start")
        for shape, action in (
            ("truncated", "failed"),
            ("lookup fails", "failed"),
            ("intact", "reused"),
        ):
            with self.subTest(shape=shape):
                if shape == "truncated":
                    self.put(path, bad, shape)
                elif shape == "intact":
                    path.unlink()
                    path.write_bytes(intact)
                before = self.snapshot(directory)
                manifest = store_files_module.StoreManifest(self.store)
                command = store_module.StoreCommand(spec, inputs, identity, 60.0, runner, manifest)
                with self.failed_lookup(bad, enabled=shape == "lookup fails"):
                    command.classify([planned])
                outcome = command.process(planned)
                self.assertEqual(outcome.action, action)
                if action == "failed":
                    self.assertIn(str(path), outcome.messages[0])
                self.assertEqual(self.snapshot(directory), before)

    def test_one_transient_read_error_deletes_and_runs_nothing(self):
        self.command()
        bad = self.keys()[0]
        directory = self.store / "runs" / bad
        (directory / "sentinel").write_text("must survive")
        before = self.snapshot(directory)
        runs = self.runs_logged()
        # Failing in the command's one lookup of the key: a failed key, nothing deleted or run.
        with self.failed_read(bad, 2) as raised:
            status, out, err = self.command()
        self.assertEqual(raised, [directory / "record.json"])
        self.assertEqual(status, 2, out + err)
        self.assertIn(f"{bad}: {UNREADABLE_RECORD}", out)
        self.assertEqual(self.snapshot(directory), before)
        self.assertEqual(self.runs_logged(), runs)
        # Failing in the executor's scan: its builds skip the record, and the key's own lookup
        # reads it and reuses the key.
        with self.failed_read(bad, 1) as raised:
            status, out, err = self.command()
        self.assertEqual(raised, [directory / "record.json"])
        self.assertEqual(status, 0, out + err)
        self.assertIn("reused 2", out)
        self.assertEqual(self.snapshot(directory), before)
        self.assertEqual(self.runs_logged(), runs)
        status, out, _ = self.command()
        self.assertEqual(status, 0, out)
        self.assertIn("reused 2", out)

    def test_a_transient_error_on_a_stale_keys_lookup_is_an_unreadable_record(self):
        """Control: with the simulation metadata edited, both stored keys are refused for changed
        run-time inputs. A transient read error on one key's single lookup reports that key as an
        unreadable record, never as changed run-time inputs; nothing under its directory changes
        and nothing runs. The next command, without the error, refuses it for its inputs."""
        self.command()
        bad = self.keys()[0]
        directory = self.store / "runs" / bad
        info = self.root / "simulations/mini-millennium/simulation_info.yaml"
        text = info.read_text()
        self.assertIn("omega_matter: 0.25", text)
        info.write_text(text.replace("omega_matter: 0.25", "omega_matter: 0.26", 1))
        before = self.snapshot(directory)
        runs = self.runs_logged()
        with self.failed_read(bad, 2) as raised:
            status, out, err = self.command()
        self.assertEqual(raised, [directory / "record.json"])
        self.assertEqual(status, 2, out + err)
        self.assertIn(f"{bad}: {UNREADABLE_RECORD}: ", out)
        self.assertNotIn(f"{bad}: {store_inputs_module.RUN_INPUTS_CHANGED}", out)
        self.assertEqual(self.snapshot(directory), before)
        self.assertEqual(self.runs_logged(), runs)
        status, out, err = self.command()
        self.assertEqual(status, 2, out + err)
        self.assertIn(f"{bad}: {store_inputs_module.RUN_INPUTS_CHANGED}: ", out)
        self.assertEqual(self.snapshot(directory), before)
        self.assertEqual(self.runs_logged(), runs)

    def test_a_rounds_unreadable_diagnosis_survives_into_the_failure_reason(self):
        """The dispatch lookup of a key fails once (EMFILE) and the key fails as an unreadable
        record; the benchmark's later reading of the record succeeds. The reason it records keeps
        the round's diagnosis, the record named relative to the store, not the record's own
        ``verified`` latest attempt."""
        from mimic_bench.searches import _failure_reason

        self.command()
        bad = self.keys()[0]
        with self.failed_read(bad, 2) as raised:
            ran = run_named_set(self.spec(), "test", workers=1, report=lambda _: None)
        self.assertEqual(raised, [self.store / "runs" / bad / "record.json"])
        self.assertEqual(ran.keys[bad].outcome, store_module.KEY_FAILED)
        self.assertEqual(self.record(bad)["status"], "verified")  # the later reading succeeds
        reason = _failure_reason(self.store, bad, ran.keys[bad].reason)
        self.assertTrue(
            reason.startswith(f"{UNREADABLE_RECORD}: runs/{bad}/record.json (it cannot be read: "),
            reason,
        )
        self.assertNotIn(str(self.store), reason)

    def test_an_operating_system_refusal_to_read_the_record_is_a_failed_key(self):
        """A ``record.json`` the operating system refuses to read (permission denied, a link
        loop, a link below a regular file) is a failed key, named, with no remedy promising its
        reuse; the command exits 2, runs nothing, and the key's directory is unchanged."""
        status, out, _ = self.command()
        self.assertEqual(status, 0, out)
        bad = self.keys()[0]
        directory = self.store / "runs" / bad
        path = directory / "record.json"
        original = path.read_bytes()
        runs = self.runs_logged()
        for shape in ("permission denied", "a link loop", "a link below a regular file"):
            with self.subTest(shape=shape):
                if shape == "permission denied" and os.geteuid() == 0:
                    self.skipTest("root reads a file whatever its permissions")
                if shape == "permission denied":
                    before = self.snapshot(directory)
                    path.chmod(0)
                else:
                    path.unlink()
                    target = path if shape == "a link loop" else directory / "run.yaml" / "x"
                    path.symlink_to(target)
                    before = self.snapshot(directory)
                try:
                    status, out, err = self.command()
                finally:
                    if not path.is_symlink():
                        path.chmod(0o644)
                self.assertEqual(status, 2, out + err)
                self.assertIn(f"{bad}: {UNREADABLE_RECORD}: {path} (", out)
                self.assertNotIn("reused untouched", out)
                self.assertEqual(self.snapshot(directory), before)
                self.assertEqual(self.runs_logged(), runs)
                if path.is_symlink():
                    path.unlink()
                path.write_bytes(original)

    def test_each_planned_keys_record_is_read_once(self):
        """After the command's executor is constructed, each distinct planned key's record is
        looked up once (:func:`~mimic_bench.store.load_record`), and never from ``process``,
        ``_run`` or ``_reduce_kept``: on a run that runs every key, one that reuses every key,
        one that reduces kept output, and a round whose sets share keys."""
        real_init = store_module.StoreCommand.__init__
        real_load = store_module.load_record
        lock = threading.Lock()
        counts: dict[str, int] = {}
        inside: list[str] = []
        constructed = []

        def init(command, *arguments, **keywords):
            real_init(command, *arguments, **keywords)
            constructed.append(command)

        def load(store, key):
            if constructed:
                frame, names = sys._getframe(1), set()
                while frame is not None:
                    names.add(frame.f_code.co_name)
                    frame = frame.f_back
                with lock:
                    counts[key] = counts.get(key, 0) + 1
                    inside.extend(sorted(names & {"process", "_run", "_reduce_kept"}))
            return real_load(store, key)

        def counted(run):
            constructed.clear()
            counts.clear()
            inside.clear()
            with (
                mock.patch.object(store_module.StoreCommand, "__init__", init),
                mock.patch.object(store_module, "load_record", load),
            ):
                result = run()
            return result, dict(counts), list(inside)

        planned = {p.key for p in self.planned()}
        raw = yaml.safe_load(self.spec_path.read_text())
        raw["statistics"][1]["name"] = "sfrd_renamed"
        renamed = self.write_spec(raw, "renamed.yaml")
        for label, extra, spec in (
            ("run", ("--keep", "2"), None),
            ("reuse", (), None),
            ("reduce kept output", (), renamed),
        ):
            with self.subTest(command=label):
                command = functools.partial(self.command, *extra, spec=spec)
                (status, out, _), counts, inside = counted(command)
                self.assertEqual(status, 0, out)
                self.assertEqual(counts, dict.fromkeys(planned, 1))
                self.assertEqual(inside, [])
                if spec is renamed:
                    self.assertIn("reduced from kept output 2", out)
        spec = self.spec()
        u0, u1 = design_units(spec, sobol_design(spec, "test"))[:2]
        sets = [
            store_module.RoundSet(name, proposed_design(spec, name, points, seed), PROVENANCE)
            for name, points, seed in (
                ("r-a", [u0, FRESH_POINT], 11),
                ("r-b", [FRESH_POINT, u1], 12),
            )
        ]
        result, counts, inside = counted(
            lambda: store_module.run_round(spec, sets, **ROUND_ARGUMENTS, report=lambda _: None)
        )
        self.assertEqual(result.status, 0)
        self.assertEqual(len(result.keys), 3)
        self.assertEqual(counts, dict.fromkeys(result.keys, 1))
        self.assertEqual(inside, [])

    def test_a_failed_lookup_of_the_record_deletes_and_runs_nothing(self):
        self.command()
        bad = self.keys()[0]
        directory = self.store / "runs" / bad
        (directory / "sentinel").write_text("must survive")
        before = self.snapshot(directory)
        runs = self.runs_logged()
        with self.failed_lookup(bad):
            status, out, err = self.command("--retry-failed")
        self.assertEqual(status, 2, out + err)
        self.assertIn(f"{bad}: {UNREADABLE_RECORD}: {directory / 'record.json'} (", out)
        self.assertIn("Input/output error", out)
        self.assertIn("if the error was temporary, run the command again", out)
        self.assertEqual(self.snapshot(directory), before)
        self.assertEqual(self.runs_logged(), runs)

    def test_training_data_treats_an_unreadable_record_as_no_record(self):
        self.command()
        bad = self.keys()[0]
        path = self.store / "runs" / bad / "record.json"

        def view():
            data = training_data(self.spec(), self.store, ["test"])
            return [run.key for run in data.runs], data.X.tolist(), data.excluded

        self.put(path, bad, "truncated")
        unreadable = view()
        path.unlink()
        self.assertEqual(view(), unreadable)

    def test_an_absent_record_is_still_a_partial_run(self):
        self.command()
        bad = self.keys()[0]
        path = self.store / "runs" / bad / "record.json"
        path.unlink()
        status, out, _ = self.command()
        self.assertEqual(status, 0, out)
        self.assertIsNotNone(store_module.read_record(self.store, bad))


class TestFailedKeys(InProcessStoreCase):
    """A key that failed for the command is skipped (exit 2) unless --retry-failed re-runs it;
    kept output is verified again before it is reduced."""

    def renamed_spec(self, name: str = "sfrd_renamed") -> Path:
        """The spec with a statistic renamed: another reducer-set identity, the same keys."""
        raw = yaml.safe_load(self.spec_path.read_text())
        raw["statistics"][1]["name"] = name
        return self.write_spec(raw, f"{name}.yaml")

    def identity(self, spec_path: Path) -> str:
        return reducer_set_identity(self.spec(spec_path), load_mimic_helpers(self.root))

    def test_a_failed_reduction_is_skipped_with_exit_2_and_rerun_with_retry_failed(self):
        self.mode("bad_unit")
        self.assertEqual(self.command()[0], 2)
        self.assertEqual(self.runs_logged(), 2)
        status, out, _ = self.command()
        self.assertEqual(status, 2, out)
        self.assertIn(
            "reused 0, reduced from kept output 0, run 0, failed 0, skipped failed 2", out
        )
        self.assertEqual(out.count("skipped, --retry-failed re-runs it"), 2)
        self.assertIn("furlongs", out)
        self.assertEqual(self.runs_logged(), 2)
        self.mode("")
        status, out, _ = self.command("--retry-failed")
        self.assertEqual(status, 0, out)
        self.assertIn("run 2, failed 0, skipped failed 0", out)
        self.assertEqual(out.count("re-run (--retry-failed)"), 2)
        self.assertEqual(self.runs_logged(), 4)
        for key in self.keys():
            record = self.record(key)
            self.assertEqual([a["status"] for a in record["attempts"]], ["failed", "verified"])
            self.assertEqual(len(record["reductions"]), 1)

    def test_a_failed_run_is_skipped_but_unverified_and_interrupted_are_rerun(self):
        """A commit mismatch (a run failure) is skipped; an unverified attempt is re-run by
        default, as the unverified test shows step by step."""
        raw = yaml.safe_load(self.spec_path.read_text())
        raw["design"]["sets"].append({"name": "other", "size": 2})
        spec = self.write_spec(raw, "two-sets.yaml")
        self.assertEqual(self.command(spec=spec)[0], 0)
        self.mode("commit=" + "1" * 40)
        self.assertEqual(self.command(spec=spec, set_name="other")[0], 2)
        failed = [k for k in self.keys() if self.record(k)["status"] == "failed"]
        self.assertGreaterEqual(len(failed), 1)
        self.mode("")
        logged = self.runs_logged()
        status, out, _ = self.command(spec=spec, set_name="other")
        self.assertEqual(status, 2, out)
        self.assertIn(f"skipped failed {len(failed)}", out)
        self.assertEqual(self.runs_logged(), logged + 2 - len(failed))
        # A failed key's latest attempt marked interrupted instead is re-run by default.
        for key in failed:
            record = self.record(key)
            record["attempts"][-1]["status"] = "interrupted"
            record["status"] = "interrupted"
            (self.store / "runs" / key / "record.json").write_text(json.dumps(record))
        status, out, _ = self.command(spec=spec, set_name="other")
        self.assertEqual(status, 0, out)
        self.assertEqual(out.count("previous attempt interrupted"), len(failed))
        self.assertIn("skipped failed 0", out)

    def test_a_reduction_failed_under_another_identity_is_rereduced_from_kept_output(self):
        """A run whose reduction failed (output kept) is skipped under the same reducer set; once
        the reducer is fixed (here: the output's unit label, so a renamed statistic gives another
        identity), its kept output is verified and reduced with no new run, and recorded
        verified with what it failed on appended to ``recovered``. Its latest attempt is then
        verified, so the first reducer set is no longer skipped: it re-reduces the kept output."""
        self.mode("bad_unit")
        self.assertEqual(self.command("--keep", "2")[0], 2)
        first = self.identity(self.spec_path)
        for key in self.keys():
            record = self.record(key)
            self.assertEqual(record["attempts"][-1]["failed_reduction"], first)
            self.assertTrue(record["output_kept"])
        self.mode("")
        status, out, _ = self.command()
        self.assertEqual((status, "skipped failed 2" in out), (2, True), out)
        for schema in self.store.glob("output/*/metadata/output_schema.json"):
            schema.write_text(schema.read_text().replace("furlongs", "1e10 Msun/h"))
        renamed = self.renamed_spec()
        status, out, _ = self.command(spec=renamed)
        self.assertEqual(status, 0, out)
        self.assertIn(
            "reused 0, reduced from kept output 2, run 0, failed 0, skipped failed 0", out
        )
        self.assertEqual(self.runs_logged(), 2)
        second = self.identity(renamed)
        for key in self.keys():
            record = self.record(key)
            self.assertEqual(record["status"], "verified")
            (attempt,) = record["attempts"]
            self.assertEqual(attempt["status"], "verified")
            (recovered,) = attempt["recovered"]
            self.assertEqual(recovered["identity"], second)
            self.assertIn("furlongs", "; ".join(recovered["failures"]))
            self.assertEqual(list(record["reductions"]), [second])
            self.assertEqual(list(record["reduction_failures"]), [first])
        # The latest attempt is verified now, so the first reducer set is decided by the rules,
        # not by the reduction_failures history: its kept output is reduced (the unit is fixed).
        status, out, _ = self.command()
        self.assertEqual(status, 0, out)
        self.assertIn("reduced from kept output 2, run 0, failed 0, skipped failed 0", out)
        self.assertEqual(self.runs_logged(), 2)
        for key in self.keys():
            self.assertEqual(sorted(self.record(key)["reductions"]), sorted([first, second]))
            self.assertEqual(self.record(key)["reduction_failures"], {})

    def test_a_reduction_failure_without_kept_output_does_not_skip_a_later_verified_attempt(self):
        """(a) Reduction fails under Y with no kept output; a command under Z re-runs it to a
        verified attempt; a later command under Y is not skipped (the latest attempt is
        verified, whatever reduction_failures holds) and, with no kept output, re-runs."""
        y, z = self.spec_path, self.renamed_spec()
        self.mode("bad_unit")
        self.assertEqual(self.command()[0], 2)
        for key in self.keys():
            attempt = self.record(key)["attempts"][-1]
            self.assertEqual(attempt["failed_reduction"], self.identity(y))
            self.assertFalse(self.record(key)["output_kept"])
        self.mode("")
        status, out, _ = self.command(spec=z)
        self.assertEqual(status, 0, out)
        self.assertIn("run 2, failed 0, skipped failed 0", out)
        self.assertEqual(out.count("previous attempt failed"), 2)
        for key in self.keys():
            record = self.record(key)
            self.assertEqual([a["status"] for a in record["attempts"]], ["failed", "verified"])
            self.assertIn(self.identity(y), record["reduction_failures"])
        status, out, _ = self.command(spec=y)
        self.assertEqual(status, 0, out)
        self.assertIn("run 2, failed 0, skipped failed 0", out)
        self.assertEqual(out.count("re-run: no kept output for the new reducer set"), 2)
        self.assertEqual(self.runs_logged(), 6)

    def test_a_kept_outputs_reduction_failure_is_skipped_under_it_and_rereduced_under_another(
        self,
    ):
        """(b) A kept, verified output whose reduction under Y fails is recorded on the latest
        attempt (failed, failed_reduction Y), then skipped under Y and re-reduced under Z."""
        self.assertEqual(self.command("--keep", "2")[0], 0)
        first = self.identity(self.spec_path)
        schemas = list(self.store.glob("output/*/metadata/output_schema.json"))
        self.assertEqual(len(schemas), 2)
        for schema in schemas:
            schema.write_text(schema.read_text().replace("1e10 Msun/h", "furlongs", 1))
        y, z = self.renamed_spec("sfrd_y"), self.renamed_spec("sfrd_z")
        status, out, _ = self.command(spec=y)
        self.assertEqual(status, 2, out)
        self.assertIn("reduced from kept output 0, run 0, failed 2", out)
        for key in self.keys():
            record = self.record(key)
            (attempt,) = record["attempts"]
            self.assertEqual(
                (attempt["status"], attempt["failed_reduction"]), ("failed", self.identity(y))
            )
            self.assertIn("furlongs", attempt["failures"][-1])
            self.assertEqual(record["status"], "failed")
            self.assertEqual(list(record["reductions"]), [first])
        status, out, _ = self.command(spec=y)
        self.assertEqual(status, 2, out)
        self.assertIn("skipped failed 2", out)
        for schema in schemas:
            schema.write_text(schema.read_text().replace("furlongs", "1e10 Msun/h"))
        status, out, _ = self.command(spec=z)
        self.assertEqual(status, 0, out)
        self.assertIn("reduced from kept output 2, run 0, failed 0, skipped failed 0", out)
        self.assertEqual(self.runs_logged(), 2)
        for key in self.keys():
            (attempt,) = self.record(key)["attempts"]
            self.assertEqual(attempt["status"], "verified")
            self.assertEqual(attempt["recovered"][-1]["identity"], self.identity(z))

    def test_two_failing_identities_in_turn_leave_failed_reduction_naming_the_latest(self):
        """(c) Kept output whose reduction fails under Y, then under Z: failed_reduction names Z,
        reduction_failures holds both; Y is then not skipped (the latest failure is Z's)."""
        self.assertEqual(self.command("--keep", "2")[0], 0)
        for schema in self.store.glob("output/*/metadata/output_schema.json"):
            schema.write_text(schema.read_text().replace("1e10 Msun/h", "furlongs", 1))
        y, z = self.renamed_spec("sfrd_y"), self.renamed_spec("sfrd_z")
        self.assertEqual(self.command(spec=y)[0], 2)
        status, out, _ = self.command(spec=z)
        self.assertEqual(status, 2, out)
        self.assertIn("failed 2, skipped failed 0", out)
        for key in self.keys():
            record = self.record(key)
            self.assertEqual(record["attempts"][-1]["failed_reduction"], self.identity(z))
            self.assertEqual(
                sorted(record["reduction_failures"]), sorted([self.identity(y), self.identity(z)])
            )
            self.assertEqual(len(record["attempts"][-1]["failures"]), 2)
        status, out, _ = self.command(spec=y)
        self.assertIn("failed 2, skipped failed 0", out)
        for key in self.keys():
            self.assertEqual(self.record(key)["attempts"][-1]["failed_reduction"], self.identity(y))
        self.assertEqual(self.runs_logged(), 2)

    def test_the_skip_message_gives_the_latest_attempts_failure(self):
        """A reduction failure, then --retry-failed into run failures (exit 1): the first
        failing re-run is unverified (the reduction-only failure was not a run failure), the
        second failed; the default command then reports the run failure, not the older
        reduction failure."""
        self.mode("bad_unit")
        self.assertEqual(self.command()[0], 2)
        self.mode("exit1")
        status, out, _ = self.command("--retry-failed")
        self.assertEqual(status, 2, out)
        self.assertIn("furlongs", out)  # the re-run's reason names the failure it retries
        status, out, _ = self.command()  # unverified is re-run by default; it fails again
        self.assertEqual(status, 2, out)
        self.assertEqual(out.count("previous attempt unverified"), 2)
        for key in self.keys():
            record = self.record(key)
            statuses = [a["status"] for a in record["attempts"]]
            self.assertEqual(statuses, ["failed", "unverified", "failed"])
            self.assertIsNone(record["attempts"][-1].get("failed_reduction"))
            self.assertTrue(record["reduction_failures"])
        status, out, _ = self.command()
        self.assertEqual(status, 2, out)
        self.assertIn("skipped failed 2", out)
        skipped = [line for line in out.splitlines() if "skipped, --retry-failed" in line]
        self.assertEqual(len(skipped), 2)
        for line in skipped:
            self.assertIn("exit status 1", line)
            self.assertNotIn("furlongs", line)

    def set_unit(self, old: str, new: str) -> None:
        """Rewrite the first ``old`` unit label of each kept output's schema to ``new``: a
        reduction of it then fails (``furlongs``) or succeeds again; verification never reads
        the schema."""
        schemas = list(self.store.glob("output/*/metadata/output_schema.json"))
        self.assertEqual(len(schemas), 2)
        for schema in schemas:
            schema.write_text(schema.read_text().replace(old, new, 1))

    def test_a_reduction_is_reused_after_another_identitys_reduction_failed(self):
        """Steer 3 (1): X reduces (output kept); Y's reduction of the kept output fails under
        --keep 0 (output deleted, latest attempt failed by Y); X is still reused, with no run."""
        self.assertEqual(self.command("--keep", "2")[0], 0)
        self.set_unit("1e10 Msun/h", "furlongs")
        y = self.renamed_spec("sfrd_y")
        status, out, _ = self.command("--keep", "0", spec=y)
        self.assertEqual(status, 2, out)
        for key in self.keys():
            record = self.record(key)
            self.assertEqual(record["status"], "failed")
            self.assertEqual(record["attempts"][-1]["failed_reduction"], self.identity(y))
            self.assertFalse(record["output_kept"])
            self.assertFalse((self.store / "output" / key).exists())
        status, out, _ = self.command()
        self.assertEqual(status, 0, out)
        self.assertIn(
            "reused 2, reduced from kept output 0, run 0, failed 0, skipped failed 0", out
        )
        self.assertEqual(self.runs_logged(), 2)

    def test_a_failing_rerun_after_a_reduction_only_failure_is_unverified(self):
        """Steer 3 (2): a reduction-only failure under X is not a run failure, so a re-run under
        Y that fails its checks is recorded unverified (re-run by default), not failed."""
        self.mode("bad_unit")
        self.assertEqual(self.command()[0], 2)
        y = self.renamed_spec("sfrd_y")
        self.mode("unverified")
        status, out, _ = self.command(spec=y)
        self.assertEqual(status, 2, out)
        self.assertIn("skipped failed 0", out)
        for key in self.keys():
            statuses = [a["status"] for a in self.record(key)["attempts"]]
            self.assertEqual(statuses, ["failed", "unverified"])
        self.mode("")
        status, out, _ = self.command(spec=y)
        self.assertEqual(status, 0, out)
        self.assertEqual(out.count("previous attempt unverified"), 2)
        for key in self.keys():
            statuses = [a["status"] for a in self.record(key)["attempts"]]
            self.assertEqual(statuses, ["failed", "unverified", "verified"])

    def test_two_recoveries_on_one_attempt_keep_both_entries(self):
        """Steer 3 (4): Y fails, Z recovers; W fails, V recovers: recovered holds two entries,
        the first exactly as Z's recovery wrote it."""
        self.assertEqual(self.command("--keep", "2")[0], 0)
        y, z, w, v = (self.renamed_spec(f"sfrd_{name}") for name in "yzwv")
        self.set_unit("1e10 Msun/h", "furlongs")
        self.assertEqual(self.command(spec=y)[0], 2)
        self.set_unit("furlongs", "1e10 Msun/h")
        self.assertEqual(self.command(spec=z)[0], 0)
        first = {key: self.record(key)["attempts"][-1]["recovered"] for key in self.keys()}
        for recovered in first.values():
            self.assertEqual(len(recovered), 1)
            self.assertEqual(recovered[0]["identity"], self.identity(z))
        self.set_unit("1e10 Msun/h", "furlongs")
        self.assertEqual(self.command(spec=w)[0], 2)
        for key in self.keys():
            attempt = self.record(key)["attempts"][-1]
            self.assertEqual(
                (attempt["status"], attempt["failed_reduction"]), ("failed", self.identity(w))
            )
        self.set_unit("furlongs", "1e10 Msun/h")
        status, out, _ = self.command(spec=v)
        self.assertEqual(status, 0, out)
        self.assertIn("reduced from kept output 2, run 0", out)
        for key in self.keys():
            (attempt,) = self.record(key)["attempts"]
            self.assertEqual(attempt["status"], "verified")
            recovered = attempt["recovered"]
            self.assertEqual(len(recovered), 2)
            self.assertEqual(recovered[0], first[key][0])
            self.assertEqual(recovered[1]["identity"], self.identity(v))
            self.assertTrue(
                any(self.identity(w)[:12] in f or "furlongs" in f for f in recovered[1]["failures"])
            )
        self.assertEqual(self.runs_logged(), 2)

    def test_kept_output_failing_verification_is_rerun_not_rereduced(self):
        """Known-bad: a kept output whose recorded parameter MD5 no longer matches its run file
        is re-run as a new attempt; the known-good case is the kept-output test above."""
        self.assertEqual(self.command("--keep", "2")[0], 0)
        for info in self.store.glob("output/*/metadata/version_info.json"):
            document = json.loads(info.read_text())
            document["parameters"]["parameter_md5_checksum"] = "f" * 32
            info.write_text(json.dumps(document))
        status, out, _ = self.command(spec=self.renamed_spec())
        self.assertEqual(status, 0, out)
        self.assertIn("reused 0, reduced from kept output 0, run 2", out)
        self.assertEqual(out.count("kept output failed verification"), 2)
        self.assertIn("parameter_md5_checksum", out)
        self.assertEqual(self.runs_logged(), 4)
        for key in self.keys():
            record = self.record(key)
            self.assertEqual([a["status"] for a in record["attempts"]], ["verified", "verified"])
            self.assertEqual(len(record["reductions"]), 2)


DATA_FILE = "models/sage16/modules/cooling/CoolFunctions/solar.cie"
"""A model package data file the run-time input tests write into the fake root."""

NOT_DATA_FILES = (
    "models/sage16/modules/cooling/cooling.c",
    "models/sage16/modules/cooling/cooling.h",
    "models/sage16/modules/cooling/README.md",
    "models/sage16/modules/cooling/CoolFunctions/ABOUT.txt",
    "models/sage16/modules/cooling/helper.py",
    "models/sage16/modules/cooling/module_info.yaml",
    "models/sage16/modules/_tests/table.cie",
    "models/sage16/modules/cooling/__pycache__/table.cie",
    "models/sage16/modules/.DS_Store",
    "models/sage16/modules/cooling/.hidden/table.cie",
)
"""Files below the package's ``modules/`` that are not run-time data: sources, documentation,
metadata, test files and hidden files."""


class TestRunTimeInputs(InProcessStoreCase):
    """The files a run reads that its key does not hash: ``simulation_info.yaml`` (by its parsed
    content) and the model package's data files (by their bytes). Each new attempt records them
    under ``run_inputs``; a key whose latest attempt records other ones is a failed key, named,
    never re-run, reduced or rewritten, when any attempt of it passed, and otherwise (every attempt
    failed, was unverified or was interrupted) follows the status rules and is re-run with the
    current inputs; a record that records none is reused as before."""

    INFO = "simulations/mini-millennium/simulation_info.yaml"

    def info_path(self) -> Path:
        return self.root / self.INFO

    def edit_info(self, old: str, new: str) -> None:
        text = self.info_path().read_text()
        self.assertIn(old, text)
        self.info_path().write_text(text.replace(old, new, 1))

    def record_bytes(self) -> dict[str, bytes]:
        return {
            key: (self.store / "runs" / key / "record.json").read_bytes() for key in self.keys()
        }

    def write_package_files(self) -> None:
        for relative in (DATA_FILE, *NOT_DATA_FILES):
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"{relative}\n")

    def assert_refused(self, roles: list[str], recorded: dict, current: dict) -> None:
        """A run, with and without --retry-failed, refuses every key naming each role with its
        recorded and current hashes, runs nothing and leaves every record byte-unchanged."""
        before = self.record_bytes()
        runs = self.runs_logged()
        for extra in ((), ("--retry-failed",)):
            with self.subTest(extra=extra):
                status, out, err = self.command(*extra)
                self.assertEqual(status, 2, out + err)
                for key in self.keys():
                    self.assertIn(f"{key}: {store_inputs_module.RUN_INPUTS_CHANGED}: ", out)
                for role in roles:
                    self.assertIn(
                        f"{role} recorded {recorded[role][:12]}, now {current[role][:12]}", out
                    )
                self.assertIn("made under other run-time inputs", out)
                self.assertIn("restore the file, or use a new store", out)
                self.assertIn(f"error: {store_inputs_module.RUN_INPUTS_CHANGED}: ", out)
                self.assertIn("reused 0, reduced from kept output 0, run 0, failed 2", out)
                self.assertEqual(self.runs_logged(), runs)
                self.assertEqual(self.record_bytes(), before)

    def test_an_edited_value_refuses_each_key_and_restoring_the_file_reuses_them(self):
        status, out, _ = self.command()
        self.assertEqual(status, 0, out)
        recorded = store_inputs_module.run_time_inputs(self.spec())
        self.assertEqual(list(recorded), ["simulation_info"])  # the fake package has no data
        for key in self.keys():
            record = self.record(key)
            self.assertEqual(record["record_version"], store_module.RECORD_VERSION)
            self.assertEqual(record["attempts"][-1][store_inputs_module.RUN_INPUTS], recorded)
        self.assertEqual(store_module.RECORD_VERSION, 2)
        original = self.info_path().read_bytes()
        self.edit_info("omega_matter: 0.25", "omega_matter: 0.26")
        current = store_inputs_module.run_time_inputs(self.spec())
        self.assertNotEqual(current, recorded)
        self.assert_refused(["simulation_info"], recorded, current)
        self.info_path().write_bytes(original)
        status, out, _ = self.command()
        self.assertEqual(status, 0, out)
        self.assertIn("reused 2", out)

    def test_a_comment_or_layout_edit_refuses_nothing(self):
        self.assertEqual(self.command()[0], 0)
        recorded = store_inputs_module.run_time_inputs(self.spec())
        before = self.record_bytes()
        self.edit_info("# mini-Millennium", "# An edited comment\n\n# mini-Millennium")
        self.edit_info("omega_matter: 0.25", "omega_matter:    0.25   # matter density")
        self.edit_info("  box_size:\n", "\n  box_size:   \n")
        self.assertEqual(store_inputs_module.run_time_inputs(self.spec()), recorded)
        status, out, _ = self.command()
        self.assertEqual(status, 0, out)
        self.assertIn("reused 2", out)
        self.assertEqual(self.record_bytes(), before)

    def test_a_repeated_key_is_refused_naming_it(self):
        spec = self.spec()  # loaded first: the spec's own loader refuses a repeated key too
        self.edit_info("    hubble_h: 0.73\n", "    hubble_h: 0.73\n    omega_matter: 0.3\n")
        with self.assertRaises(store_files_module.StoreError) as caught:
            store_inputs_module.run_time_inputs(spec)
        self.assertIn(str(self.info_path()), str(caught.exception))
        self.assertIn("key 'omega_matter' is repeated", str(caught.exception))
        # Scalars are kept as text: an integer written another way is another input.
        self.edit_info("    omega_matter: 0.3\n", "")
        plain = store_inputs_module.run_time_inputs(spec)
        self.edit_info("first_file: 0", "first_file: 0o0")
        self.assertNotEqual(store_inputs_module.run_time_inputs(spec), plain)

    def test_a_data_file_edit_refuses_and_a_non_data_file_edit_does_not(self):
        self.write_package_files()
        status, out, _ = self.command()
        self.assertEqual(status, 0, out)
        role = f"data:{DATA_FILE}"
        recorded = store_inputs_module.run_time_inputs(self.spec())
        self.assertEqual(list(recorded), [role, "simulation_info"])
        self.assertEqual(recorded[role], sha256(f"{DATA_FILE}\n".encode()))
        for key in self.keys():
            self.assertEqual(
                self.record(key)["attempts"][-1][store_inputs_module.RUN_INPUTS], recorded
            )
        for relative in NOT_DATA_FILES:
            with self.subTest(relative=relative):
                (self.root / relative).write_text("edited\n")
                status, out, _ = self.command()
                self.assertEqual(status, 0, out)
                self.assertIn("reused 2", out)
        (self.root / DATA_FILE).write_text("edited\n")
        current = store_inputs_module.run_time_inputs(self.spec())
        self.assert_refused([role], recorded, current)

    def test_a_data_file_edited_during_the_command_stops_it(self):
        self.write_package_files()
        data = self.root / DATA_FILE
        real = store_module.verify_stored_run

        def edit_then_verify(*arguments, **keywords):
            with data.open("a") as handle:
                handle.write("x")
            return real(*arguments, **keywords)

        with mock.patch.object(store_module, "verify_stored_run", edit_then_verify):
            status, out, _ = self.command("--workers", "1")
        self.assertEqual(status, 2)
        self.assertIn(f"{data} changed during the command", out)
        self.assertEqual(self.runs_logged(), 1)  # no run starts after the change

    def test_a_record_without_run_inputs_is_reused_byte_unchanged(self):
        """An unrecorded run (every run stored before the field existed) is reused as before,
        even when the current inputs differ, and is never stamped."""
        self.assertEqual(self.command()[0], 0)
        for key in self.keys():
            path = self.store / "runs" / key / "record.json"
            record = json.loads(path.read_text())
            for attempt in record["attempts"]:
                del attempt[store_inputs_module.RUN_INPUTS]
            path.write_text(json.dumps(record, indent=2) + "\n")
        before = self.record_bytes()
        self.edit_info("omega_matter: 0.25", "omega_matter: 0.26")
        status, out, err = self.command()
        self.assertEqual(status, 0, out + err)
        self.assertIn("reused 2, reduced from kept output 0, run 0, failed 0", out)
        self.assertNotIn("run-time input", out + err)
        self.assertEqual(self.record_bytes(), before)

    def test_the_comparison_reads_only_the_latest_attempt_and_hashes_lazily(self):
        current = {"simulation_info": "a" * 64}
        unrecorded = {"attempts": [{"status": "verified", "run_inputs": {}}, {"status": "failed"}]}
        never = mock.Mock(side_effect=AssertionError("current inputs read for an unrecorded run"))
        self.assertEqual(store_inputs_module.changed_run_inputs(unrecorded, never), [])
        self.assertEqual(store_inputs_module.changed_run_inputs(None, never), [])
        recorded = {"attempts": [{"status": "verified", "run_inputs": {"data:x": "b" * 64}}]}
        self.assertEqual(
            store_inputs_module.changed_run_inputs(recorded, lambda: current),
            [("data:x", "b" * 64, None), ("simulation_info", None, "a" * 64)],
        )
        self.assertEqual(
            store_inputs_module.describe_run_inputs([("data:x", "b" * 64, None)]),
            f"data:x recorded {'b' * 12}, now absent",
        )
        same = {"attempts": [{"status": "failed", "run_inputs": dict(current)}]}
        self.assertEqual(store_inputs_module.changed_run_inputs(same, current), [])
        broken = {"attempts": [{"status": "verified", "run_inputs": "text"}]}
        self.assertEqual(
            store_inputs_module.changed_run_inputs(broken, current),
            [("simulation_info", None, "a" * 64)],
        )

    def test_a_template_naming_a_simulation_config_is_refused_before_any_run(self):
        template = self.root / "models/sage16/input/sage16_mini-millennium.yaml"
        text = template.read_text()
        template.write_text(
            text.replace("  name: mini-millennium\n", "  name: mini-millennium\n  config: x.yaml\n")
        )
        status, _, err = self.command()
        self.assertNotEqual(status, 0)
        self.assertIn("simulation.config", err)
        self.assertEqual(self.runs_logged(), 0)
        self.assertEqual(self.keys(), [])

    def test_the_repository_packages_data_files_are_its_tracked_cooling_tables(self):
        """Against this repository: sage16's run-time inputs are its simulation metadata and the
        ``.cie`` cooling tables git tracks below its ``modules/`` (an untracked stray file in the
        working tree would be a data file too, so the files git tracks are the reference)."""
        spec = load_calibration_spec(MINI_SPEC, REPO_ROOT)
        inputs = store_inputs_module.run_time_inputs(spec)
        listed = subprocess.run(
            ["git", "ls-files", "--", "models/sage16/modules"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        if listed.returncode != 0:
            self.skipTest(f"git ls-files failed: {listed.stderr.strip()}")
        tracked = [
            f"{store_inputs_module.DATA_ROLE_PREFIX}{name}"
            for name in listed.stdout.splitlines()
            if name.endswith(".cie")
        ]
        self.assertTrue(tracked)
        data = [role for role in inputs if role.startswith(store_inputs_module.DATA_ROLE_PREFIX)]
        self.assertEqual(list(inputs), sorted(inputs))
        self.assertIn("simulation_info", inputs)
        self.assertEqual(set(tracked) - set(data), set())
        stray = [role for role in data if role not in tracked]
        for role in stray:  # only an untracked file may add a role
            relative = role.removeprefix(store_inputs_module.DATA_ROLE_PREFIX)
            ignored = subprocess.run(
                ["git", "ls-files", "--error-unmatch", "--", relative],
                cwd=REPO_ROOT,
                capture_output=True,
                check=False,
            )
            self.assertNotEqual(ignored.returncode, 0, f"{role} is tracked but not a .cie table")

    def test_a_refused_key_is_a_command_error_that_stops_a_round(self):
        """A key refused for changed run-time inputs is a failed key and a command error: a round
        holding it fails with the reason among its errors (so a caller such as the benchmark's
        search stops on it rather than scoring a failed run), and runs nothing."""
        self.assertEqual(self.command()[0], 0)
        spec = self.spec()
        u0 = design_units(spec, sobol_design(spec, "test"))[0]
        self.edit_info("omega_matter: 0.25", "omega_matter: 0.26")
        runs = self.runs_logged()
        design = proposed_design(spec, "r-a", [u0], 11)
        result = store_module.run_round(
            spec,
            [store_module.RoundSet("r-a", design, PROVENANCE)],
            workers=1,
            timeout_s=60.0,
            report=lambda _: None,
        )
        self.assertEqual(result.status, store_module.EXIT_ERROR)
        [error] = result.errors
        self.assertTrue(
            error.startswith(f"{store_inputs_module.RUN_INPUTS_CHANGED}: simulation_info")
        )
        [(_, key)] = result.sets["r-a"].rows
        self.assertEqual(result.keys[key].outcome, store_module.KEY_FAILED)
        self.assertIn(store_inputs_module.RUN_INPUTS_CHANGED, result.keys[key].reason)
        self.assertEqual(result.sets["r-a"].errors, result.errors)
        self.assertEqual(self.runs_logged(), runs)

    def test_two_refused_keys_give_one_command_error(self):
        """Both stored keys refused for the same edit: each is reported with its reason, and the
        command has one error, naming the first refused key and the one other."""
        self.assertEqual(self.command()[0], 0)
        first, second = (entry.key for entry in self.planned())
        self.edit_info("omega_matter: 0.25", "omega_matter: 0.26")
        status, out, err = self.command()
        self.assertEqual(status, 2, out + err)
        for key in (first, second):
            self.assertIn(f"{key}: {store_inputs_module.RUN_INPUTS_CHANGED}: ", out)
        [error] = [line for line in out.splitlines() if line.startswith("error: ")]
        self.assertTrue(
            error.startswith(f"error: {store_inputs_module.RUN_INPUTS_CHANGED}: "), error
        )
        self.assertIn(first, error)
        self.assertNotIn(second, error)
        self.assertIn(" 1 other", error)

    def test_a_refused_key_starts_no_further_run_in_a_partly_run_set(self):
        """With one key's run directory gone and the file edited, the refused key halts the
        command: the missing key is not run (it would be recorded under the edited file and
        refused for good once the file is restored). After restoring, the set completes."""
        self.assertEqual(self.command()[0], 0)
        first, second = (entry.key for entry in self.planned())
        shutil.rmtree(self.store / "runs" / second)
        original = self.info_path().read_bytes()
        self.edit_info("omega_matter: 0.25", "omega_matter: 0.26")
        runs = self.runs_logged()
        status, out, err = self.command("--workers", "1")
        self.assertEqual(status, 2, out + err)
        self.assertIn(f"{first}: {store_inputs_module.RUN_INPUTS_CHANGED}: ", out)
        self.assertIn(f"{second}: not run: {store_inputs_module.RUN_INPUTS_CHANGED}: ", out)
        self.assertIn(f"error: {store_inputs_module.RUN_INPUTS_CHANGED}: ", out)
        self.assertIn("reused 0, reduced from kept output 0, run 0, failed 2", out)
        self.assertEqual(self.runs_logged(), runs)
        self.assertFalse((self.store / "runs" / second / "record.json").exists())
        self.info_path().write_bytes(original)
        status, out, err = self.command()
        self.assertEqual(status, 0, out + err)
        self.assertIn("reused 1, reduced from kept output 0, run 1, failed 0", out)

    def test_a_refused_key_later_in_the_planned_order_still_runs_nothing(self):
        """The refusal is decided before any key is dispatched: with the first planned key's run
        directory gone and a later key recorded under the original file, an edit runs nothing,
        with one worker or two (the missing key would otherwise be run first, under the edited
        file). After restoring, the set completes."""
        self.assertEqual(self.command()[0], 0)
        first, second = (entry.key for entry in self.planned())
        original = self.info_path().read_bytes()
        for workers in ("1", "2"):
            with self.subTest(workers=workers):
                shutil.rmtree(self.store / "runs" / first)
                self.edit_info("omega_matter: 0.25", "omega_matter: 0.26")
                runs = self.runs_logged()
                status, out, err = self.command("--workers", workers)
                self.assertEqual(status, 2, out + err)
                self.assertIn(
                    f"{second}: {store_inputs_module.RUN_INPUTS_CHANGED}: "
                    "simulation_info recorded ",
                    out,
                )
                self.assertIn(f"{first}: not run: {store_inputs_module.RUN_INPUTS_CHANGED}: ", out)
                self.assertIn(f"error: {store_inputs_module.RUN_INPUTS_CHANGED}: ", out)
                self.assertIn("reused 0, reduced from kept output 0, run 0, failed 2", out)
                self.assertEqual(self.runs_logged(), runs)
                self.assertFalse((self.store / "runs" / first / "record.json").exists())
                self.info_path().write_bytes(original)
                status, out, err = self.command("--workers", workers)
                self.assertEqual(status, 0, out + err)
                self.assertIn("reused 1, reduced from kept output 0, run 1, failed 0", out)
                self.assertEqual(self.runs_logged(), runs + 1)

    def test_a_round_refuses_before_running_its_first_key(self):
        """As in a set: a round whose first key has no record and whose second is recorded under
        the original file runs nothing after an edit; after restoring, it completes."""
        self.assertEqual(self.command()[0], 0)
        spec = self.spec()
        units = design_units(spec, sobol_design(spec, "test"))
        design = proposed_design(spec, "r-b", list(units), 11)
        first, second = (entry.key for entry in self.planned())
        shutil.rmtree(self.store / "runs" / first)
        original = self.info_path().read_bytes()
        self.edit_info("omega_matter: 0.25", "omega_matter: 0.26")
        runs = self.runs_logged()

        def round_run():
            return store_module.run_round(
                spec,
                [store_module.RoundSet("r-b", design, PROVENANCE)],
                workers=1,
                timeout_s=60.0,
                report=lambda _: None,
            )

        result = round_run()
        # The decisive condition first: nothing ran and the round failed.
        self.assertEqual((self.runs_logged(), result.status), (runs, store_module.EXIT_ERROR))
        self.assertFalse((self.store / "runs" / first / "record.json").exists())
        self.assertEqual([key for _, key in result.sets["r-b"].rows], [first, second])
        [error] = result.errors
        self.assertTrue(
            error.startswith(f"{store_inputs_module.RUN_INPUTS_CHANGED}: simulation_info")
        )
        self.assertIn(second, error)  # the refused key
        self.assertIn(
            f"not run: {store_inputs_module.RUN_INPUTS_CHANGED}", result.keys[first].reason
        )
        self.assertIn(second, result.keys[first].reason)
        self.assertIn(
            f"{store_inputs_module.RUN_INPUTS_CHANGED}: simulation_info recorded ",
            result.keys[second].reason,
        )
        self.assertNotIn("not run", result.keys[second].reason)
        self.info_path().write_bytes(original)
        result = round_run()
        self.assertEqual(result.status, store_module.EXIT_OK, result.errors)
        self.assertEqual(self.runs_logged(), runs + 1)

    def test_the_refusal_comes_before_a_kept_output_reduction_and_a_failed_attempt(self):
        """A kept output under a new reducer set is not reduced, and a key with an earlier passed
        attempt is not re-run although its latest attempt failed, when the latest attempt records
        other run-time inputs."""
        status, out, _ = self.command("--keep", "2")
        self.assertEqual(status, 0, out)
        raw = yaml.safe_load(self.spec_path.read_text())
        raw["statistics"][1]["name"] = "sfrd_renamed"
        renamed = self.write_spec(raw, "renamed.yaml")
        self.edit_info("omega_matter: 0.25", "omega_matter: 0.26")
        before = self.record_bytes()
        status, out, _ = self.command(spec=renamed)
        self.assertEqual(status, 2, out)
        self.assertIn("reused 0, reduced from kept output 0, run 0, failed 2", out)
        self.assertEqual(self.record_bytes(), before)
        for key in self.keys():
            self.assertEqual(len(list((self.store / "runs" / key / "reductions").iterdir())), 1)
            self.assertTrue((self.store / "output" / key / "model.hdf5").is_file())
        # Control, in a fresh store with no kept output: a verified attempt under the original
        # file, then a failed one (a failing re-run is unverified, then failed), then the edit.
        self.edit_info("omega_matter: 0.26", "omega_matter: 0.25")
        shutil.rmtree(self.store)
        self.assertEqual(self.command()[0], 0)
        self.mode("unverified")
        for _ in range(2):
            self.assertEqual(self.command(spec=renamed)[0], 2)
        self.mode("")
        for key in self.keys():
            attempts = self.record(key)["attempts"]
            self.assertEqual([a["status"] for a in attempts], ["verified", "unverified", "failed"])
        recorded = store_inputs_module.run_time_inputs(self.spec())
        self.edit_info("omega_matter: 0.25", "omega_matter: 0.26")
        self.assert_refused(
            ["simulation_info"], recorded, store_inputs_module.run_time_inputs(self.spec())
        )

    def test_a_key_that_passed_nothing_is_rerun_under_changed_inputs(self):
        """A key whose attempts all failed, were unverified or were interrupted holds no
        reduction: after the edit, a failed latest attempt is skipped without --retry-failed and
        re-run with it, an unverified or interrupted one is re-run, and the new attempt records
        the new ``simulation_info`` hash; nothing reports changed run-time inputs."""
        self.mode("unverified")
        self.assertEqual(self.command()[0], 2)
        self.assertEqual(self.command()[0], 2)  # the re-run fails again: failed
        self.mode("")
        recorded = store_inputs_module.run_time_inputs(self.spec())
        self.edit_info("omega_matter: 0.25", "omega_matter: 0.26")
        current = store_inputs_module.run_time_inputs(self.spec())
        before, runs = self.record_bytes(), self.runs_logged()
        status, out, err = self.command()
        self.assertEqual(status, 2, out + err)
        self.assertIn("run 0, failed 0, skipped failed 2", out)
        self.assertNotIn(store_inputs_module.RUN_INPUTS_CHANGED, out + err)
        self.assertEqual((self.runs_logged(), self.record_bytes()), (runs, before))
        status, out, err = self.command("--retry-failed")
        self.assertEqual(status, 0, out + err)
        self.assertNotIn(store_inputs_module.RUN_INPUTS_CHANGED, out + err)
        for key in self.keys():
            attempts = self.record(key)["attempts"]
            self.assertEqual([a["status"] for a in attempts], ["unverified", "failed", "verified"])
            self.assertEqual(attempts[0][store_inputs_module.RUN_INPUTS], recorded)
            self.assertEqual(attempts[-1][store_inputs_module.RUN_INPUTS], current)
        # An unverified latest attempt is re-run by a plain command.
        shutil.rmtree(self.store)
        self.edit_info("omega_matter: 0.26", "omega_matter: 0.25")
        self.mode("unverified")
        self.assertEqual(self.command()[0], 2)
        self.mode("")
        self.edit_info("omega_matter: 0.25", "omega_matter: 0.26")
        status, out, err = self.command()
        self.assertEqual(status, 0, out + err)
        self.assertNotIn(store_inputs_module.RUN_INPUTS_CHANGED, out + err)
        for key in self.keys():
            attempts = self.record(key)["attempts"]
            self.assertEqual([a["status"] for a in attempts], ["unverified", "verified"])
            self.assertEqual(attempts[-1][store_inputs_module.RUN_INPUTS], current)
        # An interrupted latest attempt is re-run too (written by hand: nothing here interrupts).
        shutil.rmtree(self.store)
        self.edit_info("omega_matter: 0.26", "omega_matter: 0.25")
        self.assertEqual(self.command()[0], 0)
        for key in self.keys():
            path = self.store / "runs" / key / "record.json"
            record = json.loads(path.read_text())
            record["attempts"][-1].update(status="interrupted", verified=False, failures=[])
            record["reductions"] = {}
            path.write_text(json.dumps(record, indent=2) + "\n")
        self.edit_info("omega_matter: 0.25", "omega_matter: 0.26")
        status, out, err = self.command()
        self.assertEqual(status, 0, out + err)
        for key in self.keys():
            attempts = self.record(key)["attempts"]
            self.assertEqual([a["status"] for a in attempts], ["interrupted", "verified"])
            self.assertEqual(attempts[-1][store_inputs_module.RUN_INPUTS], current)

    def test_a_key_that_failed_only_by_its_reduction_is_refused_under_changed_inputs(self):
        self.mode("bad_unit")
        self.assertEqual(self.command()[0], 2)
        for key in self.keys():
            self.assertIsNotNone(self.record(key)["attempts"][-1]["failed_reduction"])
        self.mode("")
        recorded = store_inputs_module.run_time_inputs(self.spec())
        self.edit_info("omega_matter: 0.25", "omega_matter: 0.26")
        self.assert_refused(
            ["simulation_info"], recorded, store_inputs_module.run_time_inputs(self.spec())
        )

    def test_a_round_applies_the_same_gate_as_a_run(self):
        """In a round (``retry_failed`` off, ``reuse_failures`` on) a key that passed nothing is
        not refused: an unverified one is reused as a failure and a failed one skipped, neither
        re-run; a key with a passed attempt is refused, naming the role."""
        spec = self.spec()
        design = proposed_design(
            spec, "r-c", [design_units(spec, sobol_design(spec, "test"))[0]], 3
        )

        def round_run():
            return store_module.run_round(
                spec,
                [store_module.RoundSet("r-c", design, PROVENANCE)],
                reuse_failures=True,
                report=lambda _: None,
                **ROUND_ARGUMENTS,
            )

        self.mode("unverified")
        self.assertEqual(round_run().status, store_module.EXIT_ERROR)  # unverified
        [(_, key)] = round_run().sets["r-c"].rows
        self.mode("")
        self.edit_info("omega_matter: 0.25", "omega_matter: 0.26")
        before, runs = self.record_bytes(), self.runs_logged()
        for latest in ("unverified", "failed"):
            with self.subTest(latest=latest):
                result = round_run()
                self.assertEqual(result.status, store_module.EXIT_ERROR)
                self.assertEqual(result.errors, ())
                self.assertEqual(result.keys[key].outcome, store_module.KEY_FAILED)
                self.assertNotIn(store_inputs_module.RUN_INPUTS_CHANGED, result.keys[key].reason)
                self.assertEqual((self.runs_logged(), self.record_bytes()), (runs, before))
                path = self.store / "runs" / key / "record.json"
                record = json.loads(path.read_text())
                record["attempts"][-1]["status"] = "failed"
                path.write_text(json.dumps(record, indent=2) + "\n")
                before = self.record_bytes()
        record["attempts"][-1].update(status="verified", failures=[])
        path.write_text(json.dumps(record, indent=2) + "\n")
        before = self.record_bytes()
        result = round_run()
        self.assertEqual(result.status, store_module.EXIT_ERROR)
        [error] = result.errors
        self.assertTrue(
            error.startswith(f"{store_inputs_module.RUN_INPUTS_CHANGED}: simulation_info")
        )
        self.assertEqual((self.runs_logged(), self.record_bytes()), (runs, before))

    def test_an_editor_backup_is_no_data_file_and_a_table_still_is(self):
        self.write_package_files()
        spec = self.spec()
        role = f"data:{DATA_FILE}"
        self.assertEqual(self.command()[0], 0)
        recorded = store_inputs_module.run_time_inputs(spec)
        before = self.record_bytes()
        for suffix in ("~", ".orig", ".bak", ".rej", ".swp", ".tmp"):
            (self.root / f"{DATA_FILE}{suffix}").write_text("a backup\n")
        self.assertEqual(list(store_inputs_module.run_time_inputs(spec)), [role, "simulation_info"])
        status, out, _ = self.command()
        self.assertEqual(status, 0, out)
        self.assertIn("reused 2", out)
        self.assertEqual(self.record_bytes(), before)
        (self.root / DATA_FILE).write_text("edited\n")
        self.assert_refused([role], recorded, store_inputs_module.run_time_inputs(spec))

    def test_a_path_valued_key_is_not_hashed_and_a_value_is(self):
        """Relocating the data (``input.simulation_dir``, ``input.snapshot_list_file``) changes no
        run-time input and refuses nothing; the file's bytes still count for the mid-command
        check; a cosmology value changes ``simulation_info``."""
        self.assertEqual(self.command()[0], 0)
        spec = self.spec()
        recorded = store_inputs_module.run_time_inputs(spec)
        before = self.record_bytes()
        self.edit_info("simulation_dir: simulations/", "simulation_dir: ./simulations/")
        self.edit_info("snapshot_list_file: simulations/", "snapshot_list_file: ./simulations/")
        self.assertEqual(store_inputs_module.run_time_inputs(spec), recorded)
        status, out, _ = self.command()
        self.assertEqual(status, 0, out)
        self.assertIn("reused 2", out)
        self.assertEqual(self.record_bytes(), before)
        self.edit_info("omega_matter: 0.25", "omega_matter: 0.26")
        self.assertNotEqual(
            store_inputs_module.run_time_inputs(spec)["simulation_info"],
            recorded["simulation_info"],
        )
        self.edit_info("omega_matter: 0.26", "omega_matter: 0.25")
        shutil.rmtree(self.store)
        real = store_module.verify_stored_run

        def relocate_then_verify(*arguments, **keywords):
            self.edit_info("simulation_dir: ./simulations/", "simulation_dir: simulations/")
            return real(*arguments, **keywords)

        with mock.patch.object(store_module, "verify_stored_run", relocate_then_verify):
            status, out, _ = self.command("--workers", "1")
        self.assertEqual(status, 2)
        self.assertIn(f"{self.info_path()} changed during the command", out)

    def test_a_round_given_other_run_inputs_stores_and_runs_nothing(self):
        self.assertEqual(self.command()[0], 0)
        spec = self.spec()
        expected = store_inputs_module.run_time_inputs(spec)
        self.edit_info("omega_matter: 0.25", "omega_matter: 0.26")
        design = proposed_design(
            spec, "r-d", [design_units(spec, sobol_design(spec, "test"))[0]], 3
        )
        before, runs = self.record_bytes(), self.runs_logged()
        with self.assertRaises(store_files_module.PlannedKeysChanged) as caught:
            store_module.run_round(
                spec,
                [store_module.RoundSet("r-d", design, PROVENANCE)],
                expected_run_inputs=expected,
                report=lambda _: None,
                **ROUND_ARGUMENTS,
            )
        self.assertIsInstance(caught.exception, store_module.RunInputsChanged)
        self.assertIn("simulation_info recorded ", str(caught.exception))
        self.assertFalse((self.store / "designs" / "r-d.csv").exists())
        self.assertEqual((self.runs_logged(), self.record_bytes()), (runs, before))

    def test_a_linked_data_directory_is_followed_and_a_loop_is_not(self):
        """A data directory reached through a link below ``modules/`` is followed (its files
        named through the link, and an edit refuses); a link back up the tree is not followed
        again; a directory that cannot be listed, or whose files cannot be inspected, is a
        StoreError naming the path."""
        shared = self.root / "shared_tables"
        shared.mkdir()
        (shared / "metals.cie").write_text("table\n")
        cooling = self.root / "models/sage16/modules/cooling"
        cooling.mkdir(parents=True)
        (cooling / "Linked").symlink_to(shared, target_is_directory=True)
        (cooling / "loop").symlink_to(cooling.parent, target_is_directory=True)
        role = "data:models/sage16/modules/cooling/Linked/metals.cie"
        spec = self.spec()
        self.assertEqual(list(store_inputs_module.run_time_inputs(spec)), [role, "simulation_info"])
        self.assertEqual(self.command()[0], 0)
        recorded = store_inputs_module.run_time_inputs(spec)
        (shared / "metals.cie").write_text("edited\n")
        self.assert_refused([role], recorded, store_inputs_module.run_time_inputs(spec))
        locked = cooling / "locked"
        locked.mkdir()
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o755)
        if os.access(locked, os.R_OK):
            self.skipTest("this user can list a directory with no permissions")
        with self.assertRaises(store_files_module.StoreError) as caught:
            store_inputs_module.run_time_inputs(spec)
        self.assertIn(str(locked), str(caught.exception))
        self.assertIn("cannot list a directory", str(caught.exception))
        # Listable but not searchable: its files cannot be inspected, which is refused too.
        locked.chmod(0o755)
        (locked / "table.cie").write_text("table\n")
        locked.chmod(0o644)
        with self.assertRaises(store_files_module.StoreError) as caught:
            store_inputs_module.run_time_inputs(spec)
        self.assertIn(str(locked / "table.cie"), str(caught.exception))
        self.assertIn("cannot inspect a file", str(caught.exception))

    def test_a_removed_link_target_is_an_absent_data_file(self):
        """A data file reached through a file link whose target is then removed is no data file:
        the inventory does not fail, and a run that recorded it is refused naming the role
        ``now absent``; other errors (above) still stop the command."""
        shared = self.root / "shared_tables"
        shared.mkdir()
        (shared / "metals.cie").write_text("table\n")
        cooling = self.root / "models/sage16/modules/cooling"
        cooling.mkdir(parents=True)
        (cooling / "metals.cie").symlink_to(shared / "metals.cie")
        role = "data:models/sage16/modules/cooling/metals.cie"
        spec = self.spec()
        self.assertEqual(self.command()[0], 0)
        recorded = store_inputs_module.run_time_inputs(spec)
        self.assertIn(role, recorded)
        (shared / "metals.cie").unlink()
        self.assertEqual(list(store_inputs_module.run_time_inputs(spec)), ["simulation_info"])
        before = self.record_bytes()
        runs = self.runs_logged()
        status, out, err = self.command()
        self.assertEqual(status, 2, out + err)
        for key in self.keys():
            self.assertIn(f"{key}: {store_inputs_module.RUN_INPUTS_CHANGED}: ", out)
        self.assertIn(f"{role} recorded {recorded[role][:12]}, now absent", out)
        self.assertEqual(self.runs_logged(), runs)
        self.assertEqual(self.record_bytes(), before)


class TestHeldFixed(StoreCase):
    """``run`` prints the keys a spec holds; a spec without substeps or switches runs."""

    def test_run_prints_the_held_keys(self):
        status, out, _ = self.command()
        self.assertEqual(status, 0, out)
        self.assertIn("held fixed at the template's values: 2 key(s)", out)
        self.assertIn("modules.parameters.AGNrecipe = 2 (a switch)", out)
        self.assertIn("modules.parameters.GlobalBaryonFraction = 0.17 (held by the", out)

    def test_a_spec_without_substeps_or_switches_runs_at_the_templates_substeps(self):
        raw = yaml.safe_load(self.spec_path.read_text())
        del raw["substeps"], raw["switches"]
        status, out, err = self.command(spec=self.write_spec(raw, "held.yaml"))
        self.assertEqual(status, 0, out + err)
        self.assertIn("held fixed at the template's values: 3 key(s)", out)
        self.assertIn("SubSteps = 10 (the spec has no substeps)", out)
        self.assertIn("modules.parameters.AGNrecipe = 2 (not in the parameter ranges", out)
        design = parse_sobol_design(self.store / "designs" / "test.csv")
        self.assertNotIn("SubSteps", design.columns)
        self.assertEqual(len(self.keys()), 2)
        for key in self.keys():
            self.assertEqual(self.record(key)["key_fields"]["substeps"], 10)
            text = (self.store / "runs" / key / "run.yaml").read_text()
            self.assertEqual(yaml.load(text, Loader=yaml.BaseLoader)["SubSteps"], "10")
        status, out, _ = self.command(spec=self.write_spec(raw, "held.yaml"))
        self.assertEqual(status, 0, out)
        self.assertIn("reused 2", out)


class TestNaN(StoreCase):
    """A reduction's NaN is written as JSON ``null``."""

    extra_statistics = [BHBM]

    def test_nan_medians_are_written_as_null(self):
        status, out, _ = self.command()
        self.assertEqual(status, 0, out)
        for key in self.keys():
            (path,) = (self.store / "runs" / key / "reductions").iterdir()
            text = path.read_text()
            self.assertNotIn("NaN", text)
            medians = json.loads(text)["statistics"]["bhbm_z0"]["median"]
            self.assertIn(None, medians)
            counts = json.loads(text)["statistics"]["bhbm_z0"]["count"]
            # A bin below min_count (5) has a null median; at or above it, a number.
            for median, count in zip(medians, counts, strict=True):
                self.assertEqual(median is None, count < 5, (median, count))


class TestEnvironmentRecord(StoreCase):
    """Each stored reduction records the reducing process's environment as its last key,
    leaving every other key's text, the training columns and the run keys unchanged; a failing
    source records None and the command still succeeds."""

    def setUp(self):
        super().setUp()
        _reset_cache()
        self.addCleanup(_reset_cache)

    def reduction_files(self) -> dict[str, Path]:
        files = {}
        for key in self.keys():
            (files[key],) = (self.store / "runs" / key / "reductions").iterdir()
        return files

    def test_known_good_the_key_is_last_and_every_other_key_is_byte_for_byte_unchanged(self):
        """The file is reduction_json's text with only its closing brace replaced by the
        appended key: the other keys' bytes are those reduction_json wrote."""
        written = []
        real = store_module.reduction_json

        def capture(reduction):
            text = real(reduction)
            written.append(text)
            return text

        with mock.patch.object(store_module, "reduction_json", capture):
            status, out, err = self.command()
        self.assertEqual(status, 0, out + err)
        files = self.reduction_files()
        self.assertEqual(len(files), 2)
        self.assertEqual(len(written), 2)
        for key, path in files.items():
            text = path.read_text()
            document = json.loads(text)
            self.assertEqual(
                list(document),
                ["identity", "definition", "code", "run", "statistics", "environment"],
            )
            self.assertEqual(document["environment"], environment())
            self.assertTrue(text.endswith("\n}\n"))
            # The text before the appended key is one of reduction_json's texts, byte for byte,
            # without its closing "\n}\n".
            heads = [original[: -len("\n}\n")] for original in written]
            self.assertTrue(all(original.endswith("\n}\n") for original in written))
            matches = [head for head in heads if text.startswith(head + ',\n  "environment": {\n')]
            self.assertEqual(len(matches), 1, key)

    def test_training_columns_and_run_keys_are_the_same_without_the_key(self):
        """The same reductions with ``environment`` removed give equal training data (values,
        variances, training identity) and equal run columns."""
        from mimic_bench.training import run_columns, training_data

        self.assertEqual(self.command()[0], 0)
        spec = self.spec()
        names = [statistic.name for statistic in spec.statistics]
        keys_before = self.keys()
        self.assertEqual(sorted(planned.key for planned in self.planned(spec)), keys_before)
        with_key = training_data(spec, self.store, ["test"])
        columns_with = {key: repr(run_columns(spec, self.store, key, names)) for key in keys_before}
        for path in self.reduction_files().values():
            document = json.loads(path.read_text())
            del document["environment"]
            path.write_text(json.dumps(document, indent=2, allow_nan=False) + "\n")
        without_key = training_data(spec, self.store, ["test"])
        columns_without = {
            key: repr(run_columns(spec, self.store, key, names)) for key in keys_before
        }
        self.assertEqual(columns_with, columns_without)
        np.testing.assert_array_equal(with_key.X, without_key.X)
        np.testing.assert_array_equal(with_key.Y, without_key.Y)
        np.testing.assert_array_equal(with_key.V, without_key.V)
        self.assertEqual(with_key.identity, without_key.identity)
        self.assertEqual(with_key.reducer_set_identity, without_key.reducer_set_identity)
        self.assertEqual(self.keys(), keys_before)

    def test_a_reused_reduction_keeps_its_record_and_a_new_one_records_its_process(self):
        self.assertEqual(self.command()[0], 0)
        files = self.reduction_files()
        before = {key: path.read_bytes() for key, path in files.items()}
        other = {"bench": {"commit": "another process"}}
        with mock.patch.object(store_module, "environment", lambda: other):
            status, out, err = self.command()
            self.assertEqual(status, 0, out + err)
            self.assertIn("reused 2, reduced from kept output 0, run 0, failed 0", out)
            self.assertEqual({key: path.read_bytes() for key, path in files.items()}, before)
            # A missing reduction file is re-reduced (here re-run) and rewritten by this process.
            missing = sorted(files)[0]
            files[missing].unlink()
            status, out, err = self.command()
            self.assertEqual(status, 0, out + err)
        self.assertEqual(json.loads(files[missing].read_text())["environment"], other)
        kept = sorted(files)[1]
        self.assertEqual(files[kept].read_bytes(), before[kept])

    def test_known_bad_failing_sources_record_none_and_the_command_succeeds(self):
        """git and the package metadata both raising (module-local stand-ins, so the fake
        Mimic's own processes are untouched): the fields are None and the command exits 0."""

        def fail(*arguments, **options):
            raise OSError("unavailable")

        broken_subprocess = mock.Mock(run=mock.Mock(side_effect=fail))
        broken_metadata = mock.Mock(version=mock.Mock(side_effect=fail))
        with (
            mock.patch.object(environment_module, "subprocess", broken_subprocess),
            mock.patch.object(environment_module, "metadata", broken_metadata),
        ):
            status, out, err = self.command()
        self.assertEqual(status, 0, out + err)
        self.assertTrue(broken_subprocess.run.called)
        for path in self.reduction_files().values():
            recorded = json.loads(path.read_text())["environment"]
            self.assertEqual(
                (recorded["bench"]["commit"], recorded["bench"]["local_changes"]), (None, None)
            )
            self.assertEqual(recorded["libraries"], dict.fromkeys(LIBRARIES))


PROVENANCE = {"source": "region.json", "sha256": "a" * 64, "seed": 7, "settings": {"n": 2}}
"""A proposed set's provenance as a caller records it."""


class TestProposedSets(StoreCase):
    """Proposed design sets: stored once, verified by the resolver, run by ``run --set``."""

    def units(self, spec=None) -> list[list[float]]:
        """The spec set ``test``'s own unit points, so a proposed set of them has its runs."""
        spec = spec or self.spec()
        return design_units(spec, sobol_design(spec, "test"))

    def store_set(self, name="prop", points=None, seed=7, provenance=None, spec=None):
        spec = spec or self.spec()
        points = self.units(spec) if points is None else points
        return write_proposed_design(spec, name, points, seed, provenance or PROVENANCE)

    def paths(self, name="prop"):
        return self.store / "designs" / f"{name}.csv", self.store / "designs" / f"{name}.json"

    def test_known_good_the_stored_files_and_record(self):
        spec = self.spec()
        design = self.store_set()
        csv_path, json_path = self.paths()
        self.assertEqual(csv_path.read_bytes(), sobol_design_text(design).encode())
        record = json.loads(json_path.read_text())
        self.assertEqual(
            {k: record[k] for k in ("kind", "set", "size", "spec", "design_seed")},
            {
                "kind": "proposed",
                "set": "prop",
                "size": 2,
                "spec": str(spec.source),
                "design_seed": spec.design.seed,
            },
        )
        self.assertEqual(record["csv_sha256"], sha256(csv_path.read_bytes()))
        self.assertEqual(record["provenance"], PROVENANCE)
        self.assertEqual(
            (record["numpy"], record["scipy"]), (np.__version__, __import__("scipy").__version__)
        )
        self.assertEqual(stored_design(spec, self.store, "prop"), design)

    def test_storing_is_idempotent_and_a_different_set_is_never_overwritten(self):
        """The same set again writes nothing (another provenance is not recorded); a set with one
        point moved, or another inert seed, under the same name is refused, the files kept."""
        self.store_set()
        csv_path, json_path = self.paths()
        before = (csv_path.read_bytes(), json_path.read_bytes(), csv_path.stat().st_mtime_ns)
        self.store_set(provenance={"other": True})
        after = (csv_path.read_bytes(), json_path.read_bytes(), csv_path.stat().st_mtime_ns)
        self.assertEqual(before, after)
        moved = self.units()
        moved[0][0] = 0.5
        for changes in ({"points": moved}, {"seed": 8}):
            with self.subTest(changes=list(changes)):
                with self.assertRaisesRegex(SobolDesignError, "never overwritten"):
                    self.store_set(**changes)
                self.assertEqual((csv_path.read_bytes(), json_path.read_bytes()), before[:2])

    def test_a_set_marked_keep_is_still_equal_but_for_keep(self):
        """``run --keep`` rewrites only ``keep`` (the JSON is left byte for byte as stored): the set
        still resolves, and storing it again is accepted without writing."""
        self.store_set()
        csv_path, json_path = self.paths()
        stored_json = json_path.read_bytes()
        self.assertEqual(self.command("--keep", "1", set_name="prop")[0], 0)
        self.assertEqual(json_path.read_bytes(), stored_json)
        kept = csv_path.read_bytes()
        self.assertEqual([row.keep for row in parse_sobol_design(csv_path).rows], [1, 0])
        self.assertEqual(stored_design(self.spec(), self.store, "prop").rows[0].keep, 1)
        self.store_set()
        self.assertEqual(csv_path.read_bytes(), kept)
        self.assertEqual(json_path.read_bytes(), stored_json)

    def test_known_bad_store_refusals(self):
        """A spec set's name, one differing only in case from a spec set's (``Test`` beside the
        spec set ``test``, which would otherwise block ``run --set test`` on a case-insensitive
        filesystem), a name outside the pattern, one differing only in case from a stored set, a
        design under another name, a design the spec does not map to, and provenance that is not
        canonical JSON (NaN, not a mapping, a non-string key at any depth) are each refused
        before anything is written."""
        spec = self.spec()
        design = proposed_design(spec, "prop", self.units(spec), 7)
        self.store_set("Other")
        cases = [
            ("test", design, PROVENANCE, "one of the spec's design sets"),
            ("Test", design, PROVENANCE, "differs only in case from the spec's design set 'test'"),
            ("../x", design, PROVENANCE, "one path component"),
            (
                "other",
                proposed_design(spec, "other", self.units(spec), 7),
                PROVENANCE,
                "differs only in case",
            ),
            ("prop2", design, PROVENANCE, "cannot be stored as set 'prop2'"),
            ("prop", design, {"x": math.nan}, "canonical JSON"),
            ("prop", design, ["not", "a", "mapping"], "must be a mapping"),
            ("prop", design, {**PROVENANCE, 1: "x"}, r"key 1 is not a string"),
            ("prop", design, {**PROVENANCE, None: "x"}, r"key None is not a string"),
            (
                "prop",
                design,
                {**PROVENANCE, "settings": {"bins": [{2: "x"}]}},
                r"provenance\['settings'\]\['bins'\]\[0\]: key 2 is not a string",
            ),
        ]
        rows = list(design.rows)
        cells = list(rows[0].cells)
        cells[1] = (cells[1][0], cells[1][1] * 2)  # the first parameter's value, doubled
        rows[0] = type(rows[0])(rows[0].row_id, tuple(cells), 0)
        edited = type(design)(design.set_name, design.columns, tuple(rows))
        cases.append(("prop", edited, PROVENANCE, "but the spec maps the row's unit coordinates"))
        for name, candidate, provenance, message in cases:
            with self.subTest(name=name, message=message):
                with StoreLock(self.store):
                    with self.assertRaisesRegex(SobolDesignError, message):
                        store_proposed_design(spec, name, candidate, provenance, print)
        self.assertEqual(
            sorted(p.name for p in (self.store / "designs").iterdir()), ["Other.csv", "Other.json"]
        )

    def test_a_csv_left_without_its_json_is_completed_only_in_the_stores_form(self):
        """Under mapping 1 (the store before mappings were versioned wrote the CSV first), an
        interrupted store leaves ``<set>.csv`` without ``<set>.json``. Storing the same set
        again writes the JSON (byte for byte the one a full store writes) and the resolver accepts
        the set; a CSV left equal in value but not in the store's form (one value rewritten in
        another notation) is refused, and nothing is written. Under mapping 2 the JSON is written
        first: a store interrupted at the CSV leaves the JSON alone and no CSV, and storing the
        same set again writes the CSV a full store writes, for a proposed and a spec set; a JSON
        left alone is not completed with another set."""
        with mock.patch.object(design_module, "MAPPING_VERSION", 1):
            self.store_set()
            csv_path, json_path = self.paths()
            stored_csv, stored_json = csv_path.read_bytes(), json_path.read_bytes()
            json_path.unlink()
            self.store_set()
            self.assertEqual(
                (csv_path.read_bytes(), json_path.read_bytes()), (stored_csv, stored_json)
            )
            self.assertEqual(
                stored_design(self.spec(), self.store, "prop"), parse_sobol_design(csv_path)
            )
            json_path.unlink()
            lines = stored_csv.decode().splitlines(keepends=True)
            cells = lines[1].split(",")
            cells[1] = f"{float(cells[1]):.17e}"  # the same float, written another way
            self.assertEqual(float(cells[1]), float(lines[1].split(",")[1]))
            other_form = "".join([lines[0], ",".join(cells), *lines[2:]]).encode()
            csv_path.write_bytes(other_form)
            with self.assertRaisesRegex(SobolDesignError, "not in the form the store writes"):
                self.store_set()
            self.assertEqual(csv_path.read_bytes(), other_form)
            self.assertFalse(json_path.exists())

        spec = self.spec()
        quiet = lambda _: None  # noqa: E731
        interrupted = OSError("interrupted")
        stores = {
            "wave": (
                lambda: self.store_set(name="wave"),
                mock.patch.object(store_designs_module, "write_atomic", side_effect=interrupted),
            ),
            "test": (
                lambda: store_design(spec, "test", None, quiet),
                mock.patch.object(store_designs_module, "_write_atomic", side_effect=interrupted),
            ),
        }
        for name, (store, cut) in stores.items():
            with self.subTest(set=name):
                csv_path, json_path = self.paths(name)
                store()
                full = csv_path.read_bytes(), json_path.read_bytes()
                self.assertEqual(json.loads(full[1])["mapping"], 2)
                csv_path.unlink()
                json_path.unlink()
                with cut, self.assertRaises(OSError):
                    store()
                self.assertEqual((csv_path.exists(), json_path.read_bytes()), (False, full[1]))
                self.assertEqual(recorded_mapping(self.store, name), 2)
                store()
                self.assertEqual((csv_path.read_bytes(), json_path.read_bytes()), full)
        # A JSON left alone is completed only for the design it describes: a proposed set of
        # other points, or the spec set after its design seed changed, is refused, writing nothing.
        csv_path, json_path = self.paths("wave")
        csv_path.unlink()
        moved = [[1.0 - unit for unit in point] for point in self.units()]
        with self.assertRaises(SobolDesignError) as caught:
            self.store_set(name="wave", points=moved)
        self.assertIn("csv_sha256", str(caught.exception))
        self.assertFalse(csv_path.exists())
        csv_path, json_path = self.paths("test")
        csv_path.unlink()
        pending = json_path.read_bytes()
        raw = yaml.safe_load(self.spec_path.read_text())
        raw["design"]["seed"] += 1
        reseeded = self.spec(self.write_spec(raw, "reseeded.yaml"))
        with self.assertRaises(SobolDesignError) as caught:
            store_design(reseeded, "test", None, quiet)
        self.assertIn("['design_seed', 'seed']", str(caught.exception))
        self.assertEqual((csv_path.exists(), json_path.read_bytes()), (False, pending))
        # A CSV left without its JSON is mapping 1: a mapping-2 set of its name does not relabel it.
        with mock.patch.object(design_module, "MAPPING_VERSION", 1):
            self.store_set(name="old")
        csv_path, json_path = self.paths("old")
        json_path.unlink()
        left = csv_path.read_bytes()
        with self.assertRaises(SobolDesignError) as caught:
            self.store_set(name="old")
        self.assertIn("design mapping 1", str(caught.exception))
        self.assertIn("design mapping 2", str(caught.exception))
        self.assertEqual((csv_path.read_bytes(), json_path.exists()), (left, False))

    def test_the_resolver_on_a_spec_with_a_fixed_substeps(self):
        """Under a spec whose SubSteps is fixed (no drawn column), a stored proposed set resolves
        equal to the set stored; the same store read under the spec with a SubSteps range refuses
        it, its columns not that spec's."""
        raw = yaml.safe_load(self.spec_path.read_text())
        raw["substeps"] = {"fixed": 12}
        fixed = self.spec(self.write_spec(raw, "fixed.yaml"))
        design = self.store_set(spec=fixed)
        self.assertNotIn("u_SubSteps_drawn", design.columns)
        self.assertEqual([row.value("SubSteps") for row in design.rows], [12, 12])
        self.assertEqual(stored_design(fixed, self.store, "prop"), design)
        with self.assertRaisesRegex(SobolDesignError, "are not the ones the spec's design has"):
            stored_design(self.spec(), self.store, "prop")

    def test_known_bad_an_edited_csv_and_a_json_without_kind_proposed_are_refused(self):
        """A value edited after storing (still in the store's form) fails the SHA-256; a value
        rewritten in another form fails the form check; a JSON without ``kind: proposed`` and a
        missing JSON are refused. Each also through ``run --set`` with exit 1, no run."""
        self.store_set()
        spec = self.spec()
        csv_path, json_path = self.paths()
        original_csv, original_json = csv_path.read_bytes(), json_path.read_bytes()
        lines = original_csv.decode().splitlines(keepends=True)
        cells = lines[1].split(",")
        cells[1] = repr(float(cells[1]) / 2)
        edits = {
            "sha": ("".join([lines[0], ",".join(cells), *lines[2:]]), None, "SHA-256"),
            "form": (
                "".join(
                    [
                        lines[0],
                        ",".join([cells[0], f"{float(lines[1].split(',')[1]):.17e}", *cells[2:]]),
                        *lines[2:],
                    ]
                ),
                None,
                "form the store writes",
            ),
            "kind": (
                None,
                json.dumps({**json.loads(original_json), "kind": "sobol"}),
                "does not say kind: proposed",
            ),
            "no kind": (
                None,
                json.dumps({k: v for k, v in json.loads(original_json).items() if k != "kind"}),
                "does not say kind: proposed",
            ),
        }
        for case, (csv_text, json_text, message) in edits.items():
            with self.subTest(case=case):
                csv_path.write_bytes(original_csv if csv_text is None else csv_text.encode())
                json_path.write_bytes(original_json if json_text is None else json_text.encode())
                with self.assertRaisesRegex(SobolDesignError, message):
                    stored_design(spec, self.store, "prop")
                status, _, err = self.command(set_name="prop")
                self.assertEqual(status, 1, err)
                self.assertRegex(err, message)
        csv_path.write_bytes(original_csv)
        json_path.unlink()
        status, _, err = self.command(set_name="prop")
        self.assertEqual(status, 1, err)
        self.assertIn("not one of the spec's sets", err)
        self.assertIn("holds no proposed set", err)
        self.assertEqual(self.runs_logged(), 0)

    def test_known_bad_a_spec_whose_range_changed_refuses_the_stored_set(self):
        """Stored under the spec, the set is refused under one whose SfrEfficiency range differs
        (its values no longer follow from its unit coordinates), through the resolver and the
        command (exit 1, no run)."""
        self.store_set()
        raw = yaml.safe_load(self.spec_path.read_text())
        raw["parameters"]["overrides"] = [{"name": "SfrEfficiency", "range": [0.02, 0.25]}]
        changed = self.write_spec(raw, "changed.yaml")
        with self.assertRaisesRegex(SobolDesignError, "row prop-0000: SfrEfficiency is"):
            stored_design(self.spec(changed), self.store, "prop")
        status, _, err = self.command(spec=changed, set_name="prop")
        self.assertEqual(status, 1, err)
        self.assertIn("ranges or scales changed", err)
        self.assertEqual(self.runs_logged(), 0)
        self.assertEqual(stored_design(self.spec(), self.store, "prop").set_name, "prop")

    def test_run_on_a_proposed_set_gives_the_spec_sets_keys(self):
        """The spec set ``test`` runs two keys; a proposed set at the same unit points (another
        inert draw, which the key excludes) maps to the same two keys, reused with no new run, and
        each record lists both sets' rows. Then a proposed set with a fresh point runs once."""
        status, out, err = self.command()
        self.assertEqual(status, 0, err)
        keys = self.keys()
        self.assertEqual((len(keys), self.runs_logged()), (2, 2))
        self.store_set()
        status, out, err = self.command(set_name="prop")
        self.assertEqual(status, 0, err)
        self.assertIn("sets prop: 2 rows, 2 runs", out)
        self.assertIn("reused 2", out)
        self.assertEqual((self.keys(), self.runs_logged()), (keys, 2))
        spec = self.spec()
        template = parse_template(spec.template.read_bytes(), spec.template)
        executable = sha256((self.root / "mimic").read_bytes())
        inputs = store_inputs_module.prepare_inputs(spec).inputs_sha256
        proposed = stored_design(spec, self.store, "prop")
        by_proposed = plan_runs(spec, template, proposed, executable, inputs)
        by_spec = self.planned()
        self.assertEqual([p.key for p in by_proposed], [p.key for p in by_spec])
        for planned in by_spec:
            index = planned.rows[0][1][-4:]  # the spec row test-NNNN and proposed row prop-NNNN
            self.assertEqual(
                self.record(planned.key)["rows"],
                [["prop", f"prop-{index}"], ["test", f"test-{index}"]],
            )
        fresh = [[0.5] * len(self.units()[0])]
        self.store_set("fresh", points=fresh)
        status, out, err = self.command(set_name="fresh")
        self.assertEqual(status, 0, err)
        self.assertEqual((len(self.keys()), self.runs_logged()), (3, 3))
        manifest = (self.store / "manifest.sha256").read_text()
        for name in ("designs/prop.csv", "designs/prop.json", "designs/fresh.csv"):
            self.assertIn(name, manifest)


class TestSobolDesign(unittest.TestCase):
    """The calibration design: deterministic, laid out as stated, the inert coordinate kept."""

    @classmethod
    def setUpClass(cls):
        cls.base = class_tmp_path(cls)
        cls.root = fake_mimic_root(
            cls.base, fake_calibration_mimic_script(), calibration_spec=MINI_SPEC
        )

    def load(self, **changes) -> object:
        raw = raw_mini_spec()
        raw.update(changes)
        path = tmp_path(self) / "spec.yaml"
        path.write_text(yaml.safe_dump(raw, sort_keys=False))
        return load_calibration_spec(path, self.root)

    def test_the_design_is_deterministic_and_raises_no_warning(self):
        spec = self.load(
            design={"seed": 5, "sets": [{"name": "a", "size": 5}, {"name": "b", "size": 3}]}
        )
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            first, second = sobol_design(spec, "a"), sobol_design(spec, "a")
        self.assertEqual(first, second)
        self.assertEqual(sobol_design_text(first), sobol_design_text(second))
        self.assertEqual(len(first.rows), 5)
        self.assertNotEqual(first.rows[0].cells, sobol_design(spec, "b").rows[0].cells)
        self.assertEqual([row.row_id for row in first.rows], [f"a-{i:04d}" for i in range(5)])
        self.assertEqual({row.keep for row in first.rows}, {0})

    def test_the_points_are_the_first_rows_of_a_base_2_draw_seeded_by_seed_plus_index(self):
        """Worked independently: scipy's Sobol, seed 5 + 1 for the second set, random_base2(2)
        for 3 rows (2^2 = 4 >= 3), the first 3 kept."""
        from scipy.stats import qmc

        spec = self.load(
            design={"seed": 5, "sets": [{"name": "a", "size": 5}, {"name": "b", "size": 3}]}
        )
        design = sobol_design(spec, "b")
        dimensions = len(spec.parameters.searched) + 2
        expected = qmc.Sobol(d=dimensions, scramble=True, rng=6).random_base2(2)[:3]
        for row, point in zip(design.rows, expected, strict=True):
            units = [row.value(f"u_{p.name}") for p in spec.parameters.searched]
            units += [row.value("u_SubSteps_drawn"), row.value("u_InertControl")]
            self.assertEqual(units, [float(u) for u in point])

    def test_columns_values_and_the_substeps_rounding(self):
        spec = self.load()
        design = sobol_design(spec, "test")
        searched = [p.name for p in spec.parameters.searched]
        expected = ["row_id"]
        for name in searched:
            expected += [f"u_{name}", name]
        expected += [
            "u_SubSteps_drawn",
            "u_SubSteps",
            "SubSteps",
            "u_InertControl",
            "InertControl",
            "keep",
        ]
        self.assertEqual(list(design.columns), expected)
        self.assertEqual(sobol_columns(spec), expected)
        for row in design.rows:
            for parameter in spec.parameters.searched:
                low, high = parameter.range
                unit = row.value(f"u_{parameter.name}")
                if parameter.scale == "log":
                    value = 10 ** (math.log10(low) + unit * (math.log10(high) - math.log10(low)))
                else:
                    value = low + unit * (high - low)
                self.assertAlmostEqual(row.value(parameter.name), value, delta=abs(value) * 1e-12)
            # SubSteps in [10, 20], log: the drawn value rounded; u_SubSteps is the integer's.
            drawn = 10 ** (1 + row.value("u_SubSteps_drawn") * math.log10(2))
            substeps = row.value("SubSteps")
            self.assertIsInstance(substeps, int)
            self.assertEqual(substeps, math.floor(drawn + 0.5))
            self.assertAlmostEqual(
                row.value("u_SubSteps"), math.log10(substeps / 10) / math.log10(2)
            )
            inert = 10 ** (-1 + 2 * row.value("u_InertControl"))
            self.assertAlmostEqual(row.value("InertControl"), inert, delta=inert * 1e-12)

    def test_a_fixed_substeps_has_only_its_constant_column(self):
        spec = self.load(substeps={"fixed": 12})
        design = sobol_design(spec, "test")
        self.assertNotIn("u_SubSteps", design.columns)
        self.assertNotIn("u_SubSteps_drawn", design.columns)
        self.assertEqual({row.value("SubSteps") for row in design.rows}, {12})

    def test_the_csv_reads_back_equal_and_a_changed_value_differs(self):
        spec = self.load()
        design = sobol_design(spec, "test")
        path = tmp_path(self) / "test.csv"
        path.write_text(sobol_design_text(design))
        parsed = parse_sobol_design(path, mapping=design.mapping)
        self.assertEqual(parsed, design)
        self.assertTrue(same_design(parsed, design))
        text = path.read_text()
        cell = text.splitlines()[1].split(",")[2]
        path.write_text(text.replace(cell, repr(float(cell) * (1 + 1e-15)), 1))
        self.assertFalse(same_design(parse_sobol_design(path), design))

    def test_malformed_csvs_are_refused(self):
        path = tmp_path(self) / "x.csv"
        for text in (
            "",
            "id,a,keep\n",
            "row_id,a,keep\nr,1.0,2\n",
            "row_id,a,keep\nr,nan,0\n",
            "row_id,a,keep\nr,1.0,0\nr,1.0,0\n",
            "row_id,SubSteps,keep\nr,1.5,0\n",
            "row_id,SubSteps,keep\nr,\u00b2,0\n",
            "row_id,SubSteps,keep\nr,\u0661\u0662,0\n",
        ):
            with self.subTest(text=text):
                path.write_text(text)
                with self.assertRaises(SobolDesignError):
                    parse_sobol_design(path)

    def test_a_csv_the_reader_cannot_parse_is_refused_naming_the_file(self):
        path = tmp_path(self) / "x.csv"
        path.write_text("row_id,a,keep\nr," + "1" * 200_000 + ",0\n")  # beyond csv's field limit
        with self.assertRaises(SobolDesignError) as caught:
            parse_sobol_design(path)
        self.assertIn(str(path), str(caught.exception))

    def test_a_column_name_collision_is_refused(self):
        """An inert coordinate named as a column the design writes, or as another column."""
        for name, substeps in (
            ("keep", None),
            ("row_id", None),
            ("SubSteps", None),
            ("u_SubSteps_drawn", None),
            ("u_SubSteps", {"fixed": 12}),
            ("u_SfrEfficiency", None),
        ):
            with self.subTest(inert=name):
                changes = {"inert_control": {"name": name, "range": [0.1, 10], "scale": "log"}}
                if substeps:
                    changes["substeps"] = substeps
                spec = self.load(**changes)
                with self.assertRaises(SobolDesignError):
                    sobol_design(spec, "test")
                with self.assertRaises(SobolDesignError):
                    sobol_columns(spec)

    def test_an_unknown_set_is_refused(self):
        with self.assertRaises(SobolDesignError):
            sobol_design(self.load(), "nonexistent")


class TestVerification(StoreCase):
    """``verify_stored_run`` makes every check ``capture.verify_run`` makes, and every snapshot."""

    def run_fake(self, document: dict) -> tuple[Path, bytes]:
        output = self.base / "verify-output"
        document["output"]["output_directory"] = str(output)
        data = dump_calibration_run_file(document).encode()
        run_file = self.base / "verify.yaml"
        run_file.write_bytes(data)
        subprocess.run(
            [str(self.root / "mimic"), "-q", str(run_file)],
            cwd=self.root,
            check=True,
            capture_output=True,
        )
        return output, data

    def document(self) -> tuple[dict, dict]:
        spec = self.spec()
        template = parse_template(spec.template.read_bytes(), spec.template)
        return self.planned(spec)[0].document, template

    def test_a_good_run_verifies_and_each_fault_is_named(self):
        document, template = self.document()
        output, data = self.run_fake(json.loads(json.dumps(document)))
        # Verify against the run file as written (its real output directory, not the placeholder).
        written = yaml.load(data.decode(), Loader=yaml.BaseLoader)
        good = verify_stored_run(output, 0, written, data, template)
        self.assertTrue(good.verified, good.failures)
        self.assertEqual((good.hubble_h, good.box_size, good.commit), (0.73, 62.5, FAKE_COMMIT))
        cases = {
            "exit status 3": (3, written, data),
            "parameter_md5_checksum": (0, written, data + b"\n"),
        }
        for fragment, (status, doc, raw) in cases.items():
            with self.subTest(fault=fragment):
                failures = verify_stored_run(output, status, doc, raw, template).failures
                self.assertTrue(any(fragment in f for f in failures), failures)
        # A run file naming another model, files, SubSteps or parameter value than Mimic recorded.
        for path, value, fragment in (
            (("model", "name"), "sage26", "ModelName"),
            (("simulation", "name"), "millennium", "SimulationName"),
            (("input", "first_file"), "1", "FirstFile"),
            (("input", "last_file"), "6", "LastFile"),
            (("SubSteps",), "99", "SubSteps"),
            (("modules", "parameters", "Yield"), "0.03", "parameter Yield"),
        ):
            with self.subTest(fault=fragment):
                doc = json.loads(json.dumps(written))
                node = doc
                for part in path[:-1]:
                    node = node[part]
                node[path[-1]] = value
                failures = verify_stored_run(output, 0, doc, data, template).failures
                self.assertTrue(any(fragment in f for f in failures), failures)
        # Parameters recorded under another template order or name set.
        reordered = dict(template)
        reordered["modules"] = dict(template["modules"])
        reordered["modules"]["parameters"] = dict(
            reversed(list(template["modules"]["parameters"].items()))
        )
        failures = verify_stored_run(output, 0, written, data, reordered).failures
        self.assertTrue(any("RunProperties/Parameters names" in f for f in failures), failures)

    def test_every_declared_snapshot_must_be_written(self):
        document, template = self.document()
        output, data = self.run_fake(json.loads(json.dumps(document)))
        written = yaml.load(data.decode(), Loader=yaml.BaseLoader)
        with h5py.File(output / "model.hdf5", "a") as handle:
            del handle["Snap048"]
        result = verify_stored_run(output, 0, written, data, template)
        self.assertFalse(result.verified)
        self.assertEqual(result.failures, ("snapshot 48 is not in model.hdf5",))
        with h5py.File(output / "model.hdf5", "a") as handle:
            del handle["Snap027"]
        failures = verify_stored_run(output, 0, written, data, template).failures
        self.assertIn("snapshot 27 is not in model.hdf5", failures)  # the first, by verify_run


GOLDEN_POINTS = [[((3 * i + 5 * j) % 17) / 16.0 for j in range(14)] for i in range(3)]
"""Three fixed unit points of the test spec's 14 inputs (13 searched parameters, then the drawn
SubSteps coordinate), each coordinate a multiple of 1/16 in [0, 1], so exact in binary."""

FRESH_POINT = [((2 * j) % 17) / 16.0 for j in range(14)]
"""A fourth fixed unit point, distinct from the spec set's and from :data:`GOLDEN_POINTS`."""

GOLDEN_KEYS = {
    "test": [
        "6f075d6605e02430d15d676aa2c590b5d48e2d2651859a6ba68603ee86918bc2",
        "9d2f84a9f92a66a3336317e65bbb088dd3e2ada8a08ea4639e114cb84c5b46ba",
    ],
    "golden": [
        "ee6431ab021021fc8a828cdf261e7d138f224435f37543b60c48a6d97dfae8c4",
        "9d01239a63b020806befc55ed0d29bfdcf7f3691c9e7052019af1690f2d0baf6",
        "bd9652e7e950027b9108c852e3bc6bd990cf4938963ef2675d0e9e3a89548e61",
    ],
}
"""The run keys :func:`golden_keys` computes under :func:`portable_from_unit`, recorded once: a
stored run's key never changes when the store gains a function."""

FIXED_FAKE_MIMIC = (
    "#!/bin/sh\n"
    'exec "$MIMIC_BENCH_FAKE_PYTHON" -c "import sys; sys.path.insert(0, sys.argv[1]); '
    'from common import run_fake_mimic; sys.exit(run_fake_mimic(sys.argv[2:]))" '
    '"$MIMIC_BENCH_FAKE_TESTS" "$@"\n'
)
"""A ``./mimic`` for a fake root whose bytes name no path (the interpreter and the tests directory
come from the environment), so its SHA-256, and with it every run key, is the same in every
checkout."""

FIXED_UTC = "2026-01-01T00:00:00+00:00"
"""The time a fixed clock (:func:`fixed_clock`) gives every timestamp the store writes."""

RUN_SET_FILES = {
    "designs/prop-a.csv": "aed026fc30a88309370285f6ee864911fb6b5a3b32ba2ad2f902299d6c308c41",
    "designs/prop-a.json": "55071df7582bd55637c52264f46e928cf8c9b7ffc2252cc91d8f76b48f786736",
    "designs/test.csv": "3d67ce220781c06f549f0a67e39c2bc1e3e790d9591b347d960c33f0745d3194",
    "designs/test.json": "6639e2e6974b6ca4f0b3832734a97bcb6e375633516d9180c06edf0d2022721a",
    "runs/127f8eb7ceb89288ad238bd6b69f464511c8d7f4eef39f52824920fae5bfd422/mimic.log": (
        "d916e18c140ccee6b44236fb00d55c8b3d92c5a3313cca35c02452b7ea179add"
    ),
    "runs/127f8eb7ceb89288ad238bd6b69f464511c8d7f4eef39f52824920fae5bfd422/record.json": (
        "36047b4fd8f389695f543860ffdf453164c6d58d92ec7de1a3b5ef73ebb4657f"
    ),
    "runs/127f8eb7ceb89288ad238bd6b69f464511c8d7f4eef39f52824920fae5bfd422/reductions/"
    "65d72204d344aefb2a3a748439b32e9e1d1b78479bdf7b590cb21d009ee35e79.json": (
        "3f12e3b156595e8575d7f26a7d5b9be13c58b4ca37788c394a55dd82124f2089"
    ),
    "runs/127f8eb7ceb89288ad238bd6b69f464511c8d7f4eef39f52824920fae5bfd422/run.yaml": (
        "eb26de3081504d0d2f7e56dd2934a6cfead70e2a62c2687cc4254733635595c5"
    ),
    "runs/4c0c8e1beabea3828083875897848ad70739fa93fce099dedaf1da21ff45bce2/mimic.log": (
        "ab9ef376ff03f6eb5f3228689d90d2fe66402121c52c0fc5bea8e8b4828ea7fc"
    ),
    "runs/4c0c8e1beabea3828083875897848ad70739fa93fce099dedaf1da21ff45bce2/record.json": (
        "5df22d15395bbbc5d00e337772bf554ee68b1f65b1540a27f7709f489522437a"
    ),
    "runs/4c0c8e1beabea3828083875897848ad70739fa93fce099dedaf1da21ff45bce2/reductions/"
    "65d72204d344aefb2a3a748439b32e9e1d1b78479bdf7b590cb21d009ee35e79.json": (
        "11ba01c42cc05d7f4d74d99bd4234e9365228aad9326acf0a728cdedfd2ad60c"
    ),
    "runs/4c0c8e1beabea3828083875897848ad70739fa93fce099dedaf1da21ff45bce2/run.yaml": (
        "2984ac100fb9c088e9b61047a574db983bffe5089c180b3fb8b34586b6f3df4b"
    ),
    "runs/b2614be990e4f22f9faa1073a95a3ee66ebb05cd3a57aee3dea08095e7afe602/mimic.log": (
        "de099cf6edc2b632a78d2ab771b9f33ca2a05216aa0fda50cfc543eb25e50a5c"
    ),
    "runs/b2614be990e4f22f9faa1073a95a3ee66ebb05cd3a57aee3dea08095e7afe602/record.json": (
        "79d50a26534821f660071cf8398cfb69db67370722a6d824c2480ac4dcaedd8a"
    ),
    "runs/b2614be990e4f22f9faa1073a95a3ee66ebb05cd3a57aee3dea08095e7afe602/reductions/"
    "65d72204d344aefb2a3a748439b32e9e1d1b78479bdf7b590cb21d009ee35e79.json": (
        "2977386d40b0fdbfd326366a82c479c9e888f481ab6e6f1c17c105e59d34df67"
    ),
    "runs/b2614be990e4f22f9faa1073a95a3ee66ebb05cd3a57aee3dea08095e7afe602/run.yaml": (
        "49316894c7ac8d955d9925e203186e42cda5cba081612146cc9b8effc7bdbcf4"
    ),
}
"""Per file :func:`run_set_fingerprint`'s store holds, the SHA-256 of its bytes with the test
directory's path replaced by ``<DIR>`` and the numpy and scipy versions by ``<version>``, recorded
once under :func:`portable_from_unit`."""

RUN_SET_RESULTS_SHA256 = "cc7943dd05968de93c1fcd7e23825ae31c4cf4b58998558e4f967360cf423586"
"""The SHA-256 of the canonical JSON (sorted keys, no spaces) of :func:`run_set_fingerprint`'s
three :class:`~mimic_bench.store.SetRun` summaries, recorded once under :func:`portable_from_unit`."""

ROUND_ARGUMENTS = {"workers": 2, "timeout_s": 60.0}
"""The worker count and timeout the round tests pass to ``run_round``."""


@contextlib.contextmanager
def fixed_clock():
    """A fake clock for the store: every UTC timestamp :data:`FIXED_UTC` and every monotonic
    reading 0 (so each attempt's ``wall_time_s`` is 0.0), so two stores filled at different times
    can be compared byte for byte."""
    clock = types.SimpleNamespace(monotonic=lambda: 0.0)
    with (
        mock.patch.object(store_files_module, "_utc_now", lambda: FIXED_UTC),
        mock.patch.object(store_module, "time", clock),
    ):
        yield


_PLATFORM_FROM_UNIT = design_module._from_unit


def portable_from_unit(unit: float, bounds: tuple[float, float], scale: str) -> float:
    """:func:`mimic_bench.design._from_unit` with its log scale in decimal arithmetic, which gives
    the same float on every platform: the C library's ``log10`` and ``pow`` can differ in the last
    bit between platforms, and a run key hashes the value's digits. The linear scale is IEEE
    arithmetic, the same everywhere, so it is left to the code under test."""
    if scale != "log":
        return _PLATFORM_FROM_UNIT(unit, bounds, scale)
    with decimal.localcontext(prec=40):
        low, high = (decimal.Decimal(bound).log10() for bound in bounds)
        return float(decimal.Decimal(10) ** (low + decimal.Decimal(unit) * (high - low)))


def golden_keys(spec) -> dict[str, list[str]]:
    """The run keys :func:`mimic_bench.store.plan_runs` gives the spec set ``test`` and a proposed
    set ``golden`` at :data:`GOLDEN_POINTS` (inert seed 3), with an executable SHA-256 of 64 ``e``
    and an ``inputs_sha256`` of 64 ``1``, so the keys depend on the spec, template and code only."""
    template = parse_template(spec.template.read_bytes(), spec.template)
    designs = {
        "test": sobol_design(spec, "test"),
        "golden": proposed_design(spec, "golden", GOLDEN_POINTS, 3),
    }
    return {
        name: [p.key for p in plan_runs(spec, template, design, "e" * 64, "1" * 64)]
        for name, design in designs.items()
    }


def tree_bytes(store: Path) -> dict[str, bytes]:
    """Every file under ``store`` by its path relative to the store, with its bytes."""
    return {
        path.relative_to(store).as_posix(): path.read_bytes()
        for path in sorted(store.rglob("*"))
        if path.is_file()
    }


class TestGoldenRunKeys(StoreCase):
    """The run keys of a fixed fixture design equal the recorded literals, on every platform."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(design_module, "_from_unit", portable_from_unit))
        self.enterContext(mock.patch.object(design_module, "MAPPING_VERSION", 1))

    def test_known_good_the_fixture_keys_equal_the_recorded_literals(self):
        self.assertEqual(golden_keys(self.spec()), GOLDEN_KEYS)

    def test_known_bad_a_moved_point_changes_its_key_and_only_its_key(self):
        """The comparison can fail: one coordinate of one golden point moved by 1/16 gives that
        row another key and leaves the others' keys as recorded."""
        spec = self.spec()
        template = parse_template(spec.template.read_bytes(), spec.template)
        moved = [list(point) for point in GOLDEN_POINTS]
        moved[1][0] = (moved[1][0] + 1.0 / 16.0) % 1.0
        design = proposed_design(spec, "golden", moved, 3)
        keys = [p.key for p in plan_runs(spec, template, design, "e" * 64, "1" * 64)]
        self.assertEqual(keys[0], GOLDEN_KEYS["golden"][0])
        self.assertNotEqual(keys[1], GOLDEN_KEYS["golden"][1])
        self.assertEqual(keys[2], GOLDEN_KEYS["golden"][2])


GOLDEN_KEY_0_MAPPING_2 = "41f7095a942cb9a19e827ed872cfb21a497e80c60fc2d2b128bad6b58814ae2d"
"""The run key of the proposed set ``golden``'s first row under design mapping 2, recorded once:
its drawn SubSteps coordinate 0.875 runs SubSteps 19 under mapping 2, 18 under mapping 1."""


class TestGoldenRunKeysMapping2(StoreCase):
    """Under design mapping 2, with no patch, the fixture's run keys equal the recorded literals
    on every platform: the spec set's and two golden rows' are mapping 1's, and the first golden
    row's differs, its SubSteps one higher."""

    def test_known_good_the_fixture_keys_equal_the_recorded_literals(self):
        self.assertEqual(design_module.MAPPING_VERSION, 2)
        spec = self.spec()
        keys = golden_keys(spec)
        self.assertEqual(keys["test"], GOLDEN_KEYS["test"])
        self.assertEqual(keys["golden"][1:], GOLDEN_KEYS["golden"][1:])
        self.assertEqual(keys["golden"][0], GOLDEN_KEY_0_MAPPING_2)
        self.assertNotEqual(keys["golden"][0], GOLDEN_KEYS["golden"][0])
        self.assertEqual(GOLDEN_POINTS[0][13], 0.875)
        substeps = [
            proposed_design(spec, "golden", GOLDEN_POINTS, 3, mapping).rows[0].value("SubSteps")
            for mapping in (1, 2)
        ]
        self.assertEqual(substeps, [18, 19])


class TestDesignMappings(InProcessStoreCase):
    """Each design records its mapping, and a stored set is read and rebuilt under its own: a
    store written under mapping 1 keeps its designs and keys under mapping 2."""

    quiet = staticmethod(lambda _: None)

    def legacy_store(self) -> dict[str, tuple[bytes, bytes, list]]:
        """The spec set ``test`` and a proposed set ``prop`` at :data:`GOLDEN_POINTS`, stored and
        run under mapping 1; per set its CSV and JSON bytes and its rows' run keys."""
        spec = self.spec()
        stored = {}
        with mock.patch.object(design_module, "MAPPING_VERSION", 1):
            write_proposed_design(spec, "prop", GOLDEN_POINTS, 3)
            for name in ("test", "prop"):
                result = run_named_set(spec, name, report=self.quiet, **ROUND_ARGUMENTS)
                self.assertEqual(result.status, 0)
                designs = self.store / "designs"
                stored[name] = (
                    (designs / f"{name}.csv").read_bytes(),
                    (designs / f"{name}.json").read_bytes(),
                    list(result.rows),
                )
        return stored

    def test_known_good_stored_mapping_1_sets_keep_their_designs_and_keys(self):
        """Under the default mapping 2, a mapping-1 spec set and proposed set (whose JSON records
        no mapping) are read and rebuilt under mapping 1, their files untouched, and a second run
        reuses every key. Known-bad control: mapping 2 builds another proposed set at the same
        points."""
        stored = self.legacy_store()
        spec = self.spec()
        for name, (csv_bytes, json_bytes, rows) in stored.items():
            with self.subTest(set=name):
                self.assertNotIn("mapping", json.loads(json_bytes))
                self.assertEqual(recorded_mapping(self.store, name), 1)
                self.assertEqual(stored_design(spec, self.store, name).mapping, 1)
                self.assertEqual(store_design(spec, name, None, self.quiet).mapping, 1)
                again = run_named_set(spec, name, report=self.quiet, **ROUND_ARGUMENTS)
                self.assertEqual(list(again.rows), rows)
                self.assertEqual({entry.outcome for entry in again.keys.values()}, {"reused"})
                designs = self.store / "designs"
                files = (designs / f"{name}.csv").read_bytes(), (
                    designs / f"{name}.json"
                ).read_bytes()
                self.assertEqual(files, (csv_bytes, json_bytes))
        mapped = proposed_design(spec, "prop", GOLDEN_POINTS, 3)
        self.assertNotEqual(sobol_design_text(mapped).encode(), stored["prop"][0])

    def test_new_sets_record_mapping_2_their_json_written_first(self):
        """A new spec set and a new proposed set record ``mapping: 2`` in their JSON, written
        before their CSV, and read back under it."""
        spec = self.spec()
        written = []

        def recording(real):
            def write(path, *arguments):
                written.append(Path(path).name)
                return real(path, *arguments)

            return write

        with (
            mock.patch.object(
                store_designs_module, "_write_json", recording(store_designs_module._write_json)
            ),
            mock.patch.object(
                store_designs_module, "_write_atomic", recording(store_designs_module._write_atomic)
            ),
            mock.patch.object(
                store_designs_module, "write_atomic", recording(store_designs_module.write_atomic)
            ),
        ):
            store_design(spec, "test", None, self.quiet)
            write_proposed_design(spec, "prop", GOLDEN_POINTS, 3)
        self.assertEqual(written, ["test.json", "test.csv", "prop.json", "prop.csv"])
        for name in ("test", "prop"):
            record = json.loads((self.store / "designs" / f"{name}.json").read_text())
            self.assertEqual(record["mapping"], 2)
            self.assertEqual(stored_design(spec, self.store, name).mapping, 2)

    def test_known_bad_an_unknown_mapping_is_refused(self):
        """A JSON recording a mapping that is not the int 1 or 2 (3, "2", true, 2.0) is refused by
        every reader and by the store, naming ``mapping``."""
        spec = self.spec()
        store_design(spec, "test", None, self.quiet)
        write_proposed_design(spec, "prop", GOLDEN_POINTS, 3)
        for name in ("test", "prop"):
            json_path = self.store / "designs" / f"{name}.json"
            record = json.loads(json_path.read_text())
            for value in (3, "2", True, 2.0):
                json_path.write_text(json.dumps({**record, "mapping": value}))
                with self.subTest(set=name, mapping=value):
                    for read, arguments in (
                        (recorded_mapping, (self.store, name)),
                        (stored_design, (spec, self.store, name)),
                        (store_design, (spec, name, None, self.quiet)),
                    ):
                        with self.assertRaisesRegex(SobolDesignError, "mapping"):
                            read(*arguments)

    def test_known_bad_a_set_stored_under_another_mapping_is_refused_naming_both(self):
        """A proposed set stored under mapping 1 is not overwritten by the same points under
        mapping 2, which build another set: the refusal names both mappings."""
        spec = self.spec()
        with mock.patch.object(design_module, "MAPPING_VERSION", 1):
            write_proposed_design(spec, "prop", GOLDEN_POINTS, 3)
        csv_path = self.store / "designs" / "prop.csv"
        before = csv_path.read_bytes()
        with self.assertRaises(SobolDesignError) as caught:
            write_proposed_design(spec, "prop", GOLDEN_POINTS, 3)
        self.assertIn("design mapping 1", str(caught.exception))
        self.assertIn("design mapping 2", str(caught.exception))
        self.assertEqual(csv_path.read_bytes(), before)

    def test_known_bad_a_mapping_2_spec_set_without_readable_provenance_names_it(self):
        """A mapping-2 spec set whose JSON is lost or unreadable is read as mapping 1
        (:func:`recorded_mapping` gives 1 for both) and refused by the reader and the store as a
        different design, naming the provenance file; the CSV is left as stored."""
        spec = self.spec()
        store_design(spec, "test", None, self.quiet)
        csv_path = self.store / "designs" / "test.csv"
        json_path = self.store / "designs" / "test.json"
        stored = csv_path.read_bytes()
        for state, damage in (("absent", json_path.unlink), ("unreadable", None)):
            with self.subTest(provenance=state):
                if damage is None:
                    json_path.write_text("{not json")
                else:
                    damage()
                self.assertEqual(recorded_mapping(self.store, "test"), 1)
                for read, error in (
                    (lambda: stored_design(spec, self.store, "test"), SpecSetNotStoredError),
                    (lambda: store_design(spec, "test", None, self.quiet), SobolDesignError),
                ):
                    with self.assertRaises(error) as caught:
                        read()
                    self.assertIn(f"test.json is {state}", str(caught.exception))
                self.assertEqual(csv_path.read_bytes(), stored)


class TestRunSetUnchanged(StoreCase):
    """A set run alone writes records, manifest and results equal to the recorded literals, on
    every platform.

    :func:`run_set_fingerprint` fills a store with :data:`FIXED_FAKE_MIMIC` under a fixed clock and
    a fixed reduction ``environment``: the spec set ``test`` (two runs), then a proposed set
    ``prop-a`` (the spec set's first point, then :data:`FRESH_POINT` twice) whose fresh key's
    reduction fails (``reuse_failures``), then ``prop-a`` again with ``retry_failed`` (the fresh key
    re-run and verified). The comparison, stated here: each file under ``runs/`` and ``designs/``,
    with the test directory's path replaced by ``<DIR>`` (it is in the run files, logs and
    messages) and the numpy and scipy versions (the designs' provenance) by ``<version>``, hashes
    to the recorded SHA-256; the manifest lists exactly those paths, sorted, each with the SHA-256
    of the file's actual bytes (so its bytes are the ones the recorded store's manifest had at this
    path); and the three results' summaries hash as recorded.
    """

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(design_module, "_from_unit", portable_from_unit))
        self.enterContext(mock.patch.object(design_module, "MAPPING_VERSION", 1))

    def run_set_fingerprint(self, directory: Path) -> tuple[dict[str, str], list[str], str]:
        """The store's normalised file digests, the manifest's paths and the results' digest."""
        directory.mkdir()
        raw = raw_mini_spec()
        raw["store"] = str(directory / "store")
        spec_path = directory / "spec.yaml"
        spec_path.write_text(yaml.safe_dump(raw, sort_keys=False))
        root = fake_mimic_root(directory, FIXED_FAKE_MIMIC, calibration_spec=spec_path)
        spec = load_calibration_spec(spec_path, root)
        environ = {
            "MIMIC_BENCH_FAKE_PYTHON": sys.executable,
            "MIMIC_BENCH_FAKE_TESTS": str(Path(__file__).resolve().parent),
        }
        marker = str(directory).encode()

        libraries = re.compile(rb'("(?:numpy|scipy)": )"[^"]*"')

        def normalise(data: bytes) -> bytes:
            """``data`` with the test directory and the numpy and scipy versions (in the designs'
            provenance) replaced, so the digests hold on every platform and library version."""
            return libraries.sub(rb'\1"<version>"', data.replace(marker, b"<DIR>"))

        def summary(result) -> dict:
            return {
                "status": result.status,
                "rows": [list(row) for row in result.rows],
                "keys": {
                    key: [entry.outcome, normalise((entry.reason or "").encode()).decode()]
                    for key, entry in sorted(result.keys.items())
                },
                "interrupted": result.interrupted,
                "errors": list(result.errors),
                "planned_with": dict(result.planned_with),
            }

        quiet = lambda _: None  # noqa: E731
        results = []
        with (
            mock.patch.dict(os.environ, environ),
            fixed_clock(),
            mock.patch.object(store_module, "environment", lambda: {"fixed": "environment"}),
        ):
            arguments = {**ROUND_ARGUMENTS, "report": quiet}
            results.append(run_named_set(spec, "test", **arguments))
            units = design_units(spec, sobol_design(spec, "test"))
            design = proposed_design(spec, "prop-a", [units[0], FRESH_POINT, FRESH_POINT], 5)
            store_designs_module.store_proposed_set(spec, "prop-a", design, PROVENANCE, quiet)
            template = parse_template(spec.template.read_bytes(), spec.template)
            inputs = store_inputs_module.prepare_inputs(spec)
            planned = plan_runs(
                spec, template, design, inputs.executable_sha256, inputs.inputs_sha256
            )
            (root / FAKE_MIMIC_MODE).write_text(f"bad_unit@{planned[1].key}")
            results.append(run_named_set(spec, "prop-a", reuse_failures=True, **arguments))
            (root / FAKE_MIMIC_MODE).unlink()
            results.append(run_named_set(spec, "prop-a", retry_failed=True, **arguments))
        store = spec.store
        files = {}
        for top in ("designs", "runs"):
            for path in sorted((store / top).rglob("*")):
                if path.is_file():
                    files[path.relative_to(store).as_posix()] = sha256(normalise(path.read_bytes()))
        listed = []
        for line in (store / "manifest.sha256").read_text().splitlines():
            digest, name = line.split("  ", 1)
            self.assertEqual(digest, sha256((store / name).read_bytes()), name)
            listed.append(name)
        summaries = json.dumps(
            [summary(result) for result in results], sort_keys=True, separators=(",", ":")
        )
        return files, listed, sha256(summaries.encode())

    def test_known_good_run_set_writes_what_it_wrote_before(self):
        files, listed, results = self.run_set_fingerprint(self.base / "fixed")
        self.assertEqual(files, RUN_SET_FILES)
        self.assertEqual(listed, sorted(RUN_SET_FILES))
        self.assertEqual(results, RUN_SET_RESULTS_SHA256)

    def test_known_good_in_process_runs_write_what_subprocess_runs_wrote(self):
        """The equivalence control: the same sequence under the in-process runner writes the
        recorded files, manifest and results (logs and records included)."""
        self.enterContext(in_process_mimic())
        files, listed, results = self.run_set_fingerprint(self.base / "fixed")
        self.assertEqual(files, RUN_SET_FILES)
        self.assertEqual(listed, sorted(RUN_SET_FILES))
        self.assertEqual(results, RUN_SET_RESULTS_SHA256)

    def test_known_good_the_goldens_hold_on_other_library_versions(self):
        with (
            mock.patch.object(np, "__version__", "9.9.9"),
            mock.patch.object(scipy, "__version__", "9.9.9"),
        ):
            files, listed, results = self.run_set_fingerprint(self.base / "fixed")
        self.assertEqual(files, RUN_SET_FILES)
        self.assertEqual(listed, sorted(RUN_SET_FILES))
        self.assertEqual(results, RUN_SET_RESULTS_SHA256)

    def test_known_bad_a_changed_record_is_seen(self):
        """The comparison can fail: a record written with one extra field changes the digests of
        the three records and nothing else."""
        real = store_module.write_record

        def write_record(store, record):
            real(store, {**record, "extra": True})

        with mock.patch.object(store_module, "write_record", write_record):
            files, listed, results = self.run_set_fingerprint(self.base / "fixed")
        changed = sorted(name for name in files if files[name] != RUN_SET_FILES[name])
        self.assertEqual(len(changed), 3)
        self.assertTrue(all(name.endswith("/record.json") for name in changed))
        self.assertEqual(results, RUN_SET_RESULTS_SHA256)


class TestRunRound(InProcessStoreCase):
    """``run_round``: several proposed sets checked, stored and run as one round under one lock.

    The round's three sets, in this canonical order: ``r-a`` at (u0, F1), ``r-b`` at (F1, F2, F2)
    and ``r-c`` at (u0, F3), where u0 is the spec set ``test``'s first unit point, F1
    :data:`FRESH_POINT` and F2, F3 the first two of :data:`GOLDEN_POINTS`. So the round has four
    distinct keys, in canonical order u0, F1, F2, F3: u0 shared by ``r-a`` and ``r-c``, F1 by
    ``r-a`` and ``r-b``, F2 twice in ``r-b``.
    """

    def points(self, spec) -> dict[str, list[float]]:
        u0 = design_units(spec, sobol_design(spec, "test"))[0]
        return {"u0": u0, "F1": FRESH_POINT, "F2": GOLDEN_POINTS[0], "F3": GOLDEN_POINTS[1]}

    def round_sets(self, spec, order=("r-a", "r-b", "r-c")) -> list:
        p = self.points(spec)
        layout = {
            "r-a": ([p["u0"], p["F1"]], 11),
            "r-b": ([p["F1"], p["F2"], p["F2"]], 12),
            "r-c": ([p["u0"], p["F3"]], 13),
        }
        return [
            store_module.RoundSet(
                name,
                proposed_design(spec, name, layout[name][0], layout[name][1]),
                {**PROVENANCE, "set": name},
            )
            for name in order
        ]

    def point_keys(self, spec) -> dict[str, str]:
        """Each point's run key, planned on its own (one row of a throwaway proposed design)."""
        template = parse_template(spec.template.read_bytes(), spec.template)
        executable = sha256((self.root / "mimic").read_bytes())
        inputs = store_inputs_module.prepare_inputs(spec).inputs_sha256
        keys = {}
        for label, point in self.points(spec).items():
            design = proposed_design(spec, "one", [point], 0)
            (planned,) = plan_runs(spec, template, design, executable, inputs)
            keys[label] = planned.key
        return keys

    def run_round(self, spec, sets, **options):
        return store_module.run_round(
            spec, sets, **{**ROUND_ARGUMENTS, "report": lambda _: None, **options}
        )

    def logged_keys(self) -> list[str]:
        """The key of each run the fake Mimic logged, in the order the runs started."""
        path = self.root / FAKE_MIMIC_RUNS
        lines = path.read_text().splitlines() if path.exists() else []
        return [Path(line).parent.name for line in lines]

    def test_known_good_each_key_runs_once_and_the_store_equals_set_by_set_runs(self):
        """Set by set (``store_proposed_set`` then a one-set ``run_round``, in canonical order,
        on a fresh store) and as one round (on another fresh store at the same path), under a
        fixed clock: both run each of the four keys once, every file of the two stores (records
        with their rows, reductions, run files, logs, designs, the manifest and the hash cache) is
        equal byte for byte, and each set's result equals its one-set round's."""
        spec = self.spec()
        keys = self.point_keys(spec)
        quiet = lambda _: None  # noqa: E731
        with fixed_clock():
            by_set = {}
            for entry in self.round_sets(spec):
                store_designs_module.store_proposed_set(
                    spec, entry.name, entry.design, entry.provenance, quiet
                )
                by_set[entry.name] = run_named_set(
                    spec, entry.name, reuse_failures=True, report=quiet, **ROUND_ARGUMENTS
                )
            self.assertEqual(sorted(self.logged_keys()), sorted(keys.values()))
            set_by_set = tree_bytes(self.store)
            self.store.rename(self.base / "store-by-set")
            (self.root / FAKE_MIMIC_RUNS).unlink()
            result = self.run_round(spec, self.round_sets(spec), reuse_failures=True)
        self.assertEqual(sorted(self.logged_keys()), sorted(keys.values()))
        self.assertEqual(tree_bytes(self.store), set_by_set)
        self.assertEqual(dict(result.sets), by_set)
        self.assertEqual(list(result.sets), ["r-a", "r-b", "r-c"])
        # Worked out by hand from the layout: each key's rows over the round, sorted.
        rows = {
            "u0": [["r-a", "r-a-0000"], ["r-c", "r-c-0000"]],
            "F1": [["r-a", "r-a-0001"], ["r-b", "r-b-0000"]],
            "F2": [["r-b", "r-b-0001"], ["r-b", "r-b-0002"]],
            "F3": [["r-c", "r-c-0001"]],
        }
        for label, key in keys.items():
            record = self.record(key)
            self.assertEqual(record["rows"], rows[label])
            self.assertEqual(len(record["attempts"]), 1)
            self.assertEqual(record["status"], "verified")
        # The round's own outcomes, in canonical order, and the shared-key credit.
        self.assertEqual(list(result.keys), [keys[label] for label in ("u0", "F1", "F2", "F3")])
        self.assertTrue(all(o.outcome == "verified" for o in result.keys.values()))
        self.assertEqual(result.status, 0)
        outcome = {
            name: {k: o.outcome for k, o in run.keys.items()} for name, run in by_set.items()
        }
        self.assertEqual(
            outcome,
            {
                "r-a": {keys["u0"]: "verified", keys["F1"]: "verified"},
                "r-b": {keys["F1"]: "reused", keys["F2"]: "verified"},
                "r-c": {keys["u0"]: "reused", keys["F3"]: "verified"},
            },
        )
        self.assertEqual(
            result.sets["r-b"].rows,
            (("r-b-0000", keys["F1"]), ("r-b-0001", keys["F2"]), ("r-b-0002", keys["F2"])),
        )

    def test_known_good_keys_are_started_in_canonical_order_and_credited_to_the_first_set(self):
        """With one worker the runs start in canonical order (u0, F1, F2, F3); the same sets in
        reverse order (``r-c``, ``r-b``, ``r-a``) start u0, F3, F1, F2 and credit u0 to ``r-c``
        (known-bad for an order taken from anything but the caller's)."""
        spec = self.spec()
        keys = self.point_keys(spec)
        result = self.run_round(spec, self.round_sets(spec), workers=1)
        self.assertEqual(self.logged_keys(), [keys[k] for k in ("u0", "F1", "F2", "F3")])
        self.assertEqual(result.sets["r-c"].keys[keys["u0"]].outcome, "reused")
        self.store.rename(self.base / "store-forward")
        (self.root / FAKE_MIMIC_RUNS).unlink()
        reverse = self.round_sets(spec, order=("r-c", "r-b", "r-a"))
        result = self.run_round(spec, reverse, workers=1)
        self.assertEqual(self.logged_keys(), [keys[k] for k in ("u0", "F3", "F1", "F2")])
        self.assertEqual(list(result.sets), ["r-c", "r-b", "r-a"])
        self.assertEqual(result.sets["r-c"].keys[keys["u0"]].outcome, "verified")
        self.assertEqual(result.sets["r-a"].keys[keys["u0"]].outcome, "reused")
        self.assertEqual(result.sets["r-a"].keys[keys["F1"]].outcome, "reused")

    def test_known_good_the_manifest_is_written_once_while_storing(self):
        """A round of three sets and four runs updates the manifest once, after its runs, and
        writes it no other way (the per-run writes made 1 + 4 + 1: known-bad); a ``run`` command
        and each ``store_proposed_set`` update it once."""
        spec = self.spec()
        calls = []
        real = store_files_module.StoreManifest

        class CountingManifest(real):
            def write(inner, *args, **kwargs):
                calls.append(("write", len(self.logged_keys())))
                return super().write(*args, **kwargs)

            def update(inner, *args, **kwargs):
                calls.append(("update", len(self.logged_keys())))
                return super().update(*args, **kwargs)

        with (
            mock.patch.object(store_module, "StoreManifest", CountingManifest),
            mock.patch.object(store_designs_module, "StoreManifest", CountingManifest),
        ):
            self.run_round(spec, self.round_sets(spec))
            self.assertEqual(calls, [("update", 4)])
            self.store.rename(self.base / "store-round")
            calls.clear()
            run_named_set(spec, "test", **ROUND_ARGUMENTS, report=lambda _: None)
            self.assertEqual([name for name, _ in calls], ["update"])
            calls.clear()
            for entry in self.round_sets(spec):
                store_designs_module.store_proposed_set(
                    spec, entry.name, entry.design, entry.provenance, lambda _: None
                )
            self.assertEqual([name for name, _ in calls], ["update"] * 3)

    def test_a_round_that_raises_after_its_runs_lists_them(self):
        """A round's manifest equals a full rebuild, and so it does when ``report`` raises on the
        round's final counts line: every key the round ran is listed."""
        spec = self.spec()
        self.run_round(spec, self.round_sets(spec)[:1])
        manifest = self.store / "manifest.sha256"
        self.assertEqual(manifest.read_bytes(), rebuilt_manifest(self.store))

        def report(line):
            if line.startswith("reused "):
                raise RuntimeError("report failed")

        with self.assertRaises(RuntimeError):
            self.run_round(spec, self.round_sets(spec), report=report)
        listed = manifest.read_text()
        for key in self.point_keys(spec).values():
            self.assertIn(f"runs/{key}/record.json", listed)
        self.assertEqual(listed.encode(), rebuilt_manifest(self.store))

    def test_known_good_a_rerun_runs_nothing_and_reports_every_key_reused(self):
        spec = self.spec()
        self.run_round(spec, self.round_sets(spec))
        started = self.logged_keys()
        designs = tree_bytes(self.store / "designs")
        result = self.run_round(spec, self.round_sets(spec))
        self.assertEqual(self.logged_keys(), started)
        self.assertEqual(tree_bytes(self.store / "designs"), designs)
        self.assertEqual(result.status, 0)
        self.assertEqual({o.outcome for o in result.keys.values()}, {"reused"})
        for name, run in result.sets.items():
            self.assertEqual(run.status, 0, name)
            self.assertEqual({o.outcome for o in run.keys.values()}, {"reused"}, name)

    def test_known_good_an_empty_round_stores_and_runs_nothing(self):
        result = self.run_round(self.spec(), [])
        self.assertEqual((result.status, dict(result.sets), dict(result.keys)), (0, {}, {}))
        self.assertEqual(self.logged_keys(), [])
        self.assertFalse((self.store / "runs").exists())
        self.assertFalse((self.store / ".lock").exists())

    def test_known_bad_a_failed_key_fails_only_its_rows(self):
        """F3 (only in ``r-c``) exits 1: it is failed in ``r-c``'s keys and in no set's errors;
        ``r-c`` is not OK, ``r-a`` and ``r-b`` are, the round's status is 2, and the other three
        keys' runs are stored verified."""
        spec = self.spec()
        keys = self.point_keys(spec)
        self.mode(f"exit1@{keys['F3']}")
        result = self.run_round(spec, self.round_sets(spec))
        self.assertEqual(result.status, 2)
        self.assertEqual(
            {name: run.status for name, run in result.sets.items()},
            {"r-a": 0, "r-b": 0, "r-c": 2},
        )
        failed = result.sets["r-c"].keys[keys["F3"]]
        self.assertEqual(failed.outcome, "failed")
        self.assertIn("exit status 1", failed.reason)
        self.assertEqual(result.keys[keys["F3"]], failed)
        for run in result.sets.values():
            self.assertEqual((run.errors, run.interrupted), ((), False))
        self.assertEqual(result.errors, ())
        for label in ("u0", "F1", "F2"):
            self.assertEqual(self.record(keys[label])["status"], "verified", label)
        self.assertEqual(self.record(keys["F3"])["status"], "unverified")

    def test_reuse_failures_reuses_a_failed_key(self):
        """After F3 failed (``unverified``), a round with ``reuse_failures`` reports it failed
        with its stored reason and does not run it; a round without re-runs it (verified now)."""
        spec = self.spec()
        keys = self.point_keys(spec)
        self.mode(f"exit1@{keys['F3']}")
        self.run_round(spec, self.round_sets(spec))
        self.mode("")
        result = self.run_round(spec, self.round_sets(spec), reuse_failures=True)
        self.assertEqual(self.logged_keys().count(keys["F3"]), 1)
        reused = result.sets["r-c"].keys[keys["F3"]]
        self.assertEqual(reused.outcome, "failed")
        self.assertIn("reused as a failure, not re-run", reused.reason)
        self.assertEqual((result.status, result.sets["r-c"].status), (2, 2))
        result = self.run_round(spec, self.round_sets(spec))
        self.assertEqual(self.logged_keys().count(keys["F3"]), 2)
        self.assertEqual(result.sets["r-c"].keys[keys["F3"]].outcome, "verified")
        self.assertEqual(result.status, 0)

    def test_known_bad_a_fatal_error_is_in_every_sets_errors(self):
        """With one worker the runs go u0, F1, F2, F3; F3's run appends a byte to a tree file, an
        input changed during the round. That fatal error is in every set's ``errors``, so
        ``r-a`` and ``r-b``, whose keys all verified, are not OK either, and it is in no key's
        outcome but F3's own. (Known-good: a failed key leaves ``errors`` empty, above.)"""
        spec = self.spec()
        keys = self.point_keys(spec)
        self.mode(f"touch_tree@{keys['F3']}")
        result = self.run_round(spec, self.round_sets(spec), workers=1)
        self.assertEqual(len(result.errors), 1)
        self.assertIn("changed during the command", result.errors[0])
        for name, run in result.sets.items():
            self.assertEqual((run.status, run.errors), (2, result.errors), name)
        for label in ("u0", "F1", "F2"):
            self.assertEqual(result.keys[keys[label]].outcome, "verified", label)
        self.assertEqual(result.keys[keys["F3"]].outcome, "failed")
        self.assertEqual(result.status, 2)

    def test_known_bad_a_shared_key_that_fails_runs_once_unlike_set_by_set_runs(self):
        """F1 (in ``r-a`` and ``r-b``) fails, in two ways: its run exits 1 (``exit1``, recorded
        ``unverified``), or its reduction fails (``bad_unit``, recorded ``failed`` with
        ``failed_reduction``). Each way, the round processes it once, reports it failed in both
        sets with ``r-a``'s reason (``r-c`` stays OK) and records the round's rows of F1 (worked by
        hand: ``r-a-0001`` and ``r-b-0000``). Set by set, the stated differences, worked by hand
        from the store's rules:

        * ``exit1`` without ``reuse_failures``: ``r-b`` re-runs it (two runs, two attempts) and
          adds its row; with ``reuse_failures``: one run, ``r-b`` adds no row (``r-a-0001`` only)
          and its reason ends ``reused as a failure, not re-run``;
        * ``bad_unit`` under either ``reuse_failures``: one run, ``r-b`` skips it as failed, adds
          no row, and its reason ends ``skipped, --retry-failed re-runs it``.
        """
        spec = self.spec()
        keys = self.point_keys(spec)
        both = [["r-a", "r-a-0001"], ["r-b", "r-b-0000"]]
        first = [["r-a", "r-a-0001"]]
        reused = "reused as a failure, not re-run"
        skipped = "skipped, --retry-failed re-runs it"
        # Per fault: the round's recorded status and reason text, then per reuse_failures the
        # set-by-set runs (and attempts), record rows and the end of r-b's reason (None: neither).
        faults = {
            "exit1": (
                "unverified",
                "exit status 1",
                {False: (2, both, None), True: (1, first, reused)},
            ),
            "bad_unit": (
                "failed",
                "reduction failed",
                {False: (1, first, skipped), True: (1, first, skipped)},
            ),
        }
        quiet = lambda _: None  # noqa: E731

        def fresh_store(label: str) -> None:
            if self.store.exists():
                self.store.rename(self.base / f"store-{label}")
            log = self.root / FAKE_MIMIC_RUNS
            if log.exists():
                log.unlink()

        for fault, (status, text, by_reuse) in faults.items():
            with self.subTest(fault=fault):
                fresh_store(f"before-{fault}")
                self.mode(f"{fault}@{keys['F1']}")
                result = self.run_round(spec, self.round_sets(spec))
                self.assertEqual(self.logged_keys().count(keys["F1"]), 1)
                record = self.record(keys["F1"])
                self.assertEqual((len(record["attempts"]), record["status"]), (1, status))
                self.assertEqual(record["rows"], both)
                failed_a = result.sets["r-a"].keys[keys["F1"]]
                failed_b = result.sets["r-b"].keys[keys["F1"]]
                self.assertEqual((failed_a.outcome, failed_b.outcome), ("failed", "failed"))
                self.assertEqual(failed_b.reason, failed_a.reason)
                self.assertIn(text, failed_a.reason)
                self.assertEqual(
                    {name: run.status for name, run in result.sets.items()},
                    {"r-a": 2, "r-b": 2, "r-c": 0},
                )
            for reuse_failures, (runs, rows, ending) in by_reuse.items():
                with self.subTest(fault=fault, reuse_failures=reuse_failures):
                    fresh_store(f"{fault}-{reuse_failures}")
                    by_set = {}
                    for entry in self.round_sets(spec)[:2]:
                        store_designs_module.store_proposed_set(
                            spec, entry.name, entry.design, entry.provenance, quiet
                        )
                        by_set[entry.name] = run_named_set(
                            spec,
                            entry.name,
                            reuse_failures=reuse_failures,
                            report=quiet,
                            **ROUND_ARGUMENTS,
                        )
                    self.assertEqual(self.logged_keys().count(keys["F1"]), runs)
                    self.assertEqual(len(self.record(keys["F1"])["attempts"]), runs)
                    self.assertEqual(self.record(keys["F1"])["rows"], rows)
                    later = by_set["r-b"].keys[keys["F1"]]
                    self.assertEqual(later.outcome, "failed")
                    if ending is None:
                        self.assertNotIn(reused, later.reason)
                        self.assertNotIn(skipped, later.reason)
                    else:
                        self.assertTrue(later.reason.endswith(ending), later.reason)

    def test_known_bad_an_exception_processing_a_key_is_that_keys_failure(self):
        """A Python exception raised while F2 is processed fails F2 only (``r-b``), the round
        goes on: the other keys are run and verified, and no set has errors."""
        spec = self.spec()
        keys = self.point_keys(spec)
        real = store_module.StoreCommand.process

        def process(command, planned):
            if planned.key == keys["F2"]:
                raise RuntimeError("a processing fault")
            return real(command, planned)

        with mock.patch.object(store_module.StoreCommand, "process", process):
            result = self.run_round(spec, self.round_sets(spec))
        failed = result.sets["r-b"].keys[keys["F2"]]
        self.assertEqual(failed.outcome, "failed")
        self.assertIn("error: RuntimeError('a processing fault')", failed.reason)
        self.assertEqual(
            {name: run.status for name, run in result.sets.items()},
            {"r-a": 0, "r-b": 2, "r-c": 0},
        )
        self.assertEqual((result.status, result.errors), (2, ()))
        self.assertEqual(sorted(self.logged_keys()), sorted(keys[k] for k in ("u0", "F1", "F3")))

    def test_known_bad_a_changed_planned_with_stores_and_runs_nothing(self):
        """The ``planned_with`` worked out here (the executable's and inputs' SHA-256, the reducer
        set's identity) is accepted (known-good); with the executable's SHA-256 changed the round
        raises ``PlannedKeysChanged`` with no set stored, no run, no manifest and no lock left."""
        spec = self.spec()
        inputs = store_inputs_module.prepare_inputs(spec)
        expected = {
            "executable_sha256": sha256((self.root / "mimic").read_bytes()),
            "inputs_sha256": inputs.inputs_sha256,
            "reducer_set_identity": reducer_set_identity(spec, inputs.helpers),
        }
        changed = {**expected, "executable_sha256": "0" * 64}
        with self.assertRaisesRegex(
            store_files_module.PlannedKeysChanged, "nothing was stored or run"
        ):
            self.run_round(spec, self.round_sets(spec), expected_planned_with=changed)
        self.assertFalse((self.store / "designs").exists())
        self.assertFalse((self.store / "runs").exists())
        self.assertEqual(self.logged_keys(), [])
        self.assertFalse((self.store / "manifest.sha256").exists())
        self.assertFalse((self.store / ".lock").exists())
        result = self.run_round(spec, self.round_sets(spec), expected_planned_with=expected)
        self.assertEqual((result.status, dict(result.planned_with)), (0, expected))
        self.assertEqual(len(self.logged_keys()), 4)

    def test_known_bad_a_set_differing_from_a_stored_one_refuses_the_round_unwritten(self):
        """``r-c`` is stored first at (u0, F3); a round of the two new sets ``r-a`` and ``r-b``,
        then ``r-c`` at other points, is refused as a ``SobolDesignError`` naming ``r-c`` in
        ``set_name``, with the store's refusal as its cause and message: neither new set is
        stored, nothing runs, no manifest is written, ``r-c``'s files are unchanged and the lock
        is released (the guard's inputs-hash cache aside). The same round with
        ``r-c`` as stored is accepted, its files left as they were (known-good)."""
        spec = self.spec()
        stored = self.round_sets(spec)[2]
        write_proposed_design(spec, "r-c", design_units(spec, stored.design), 13, stored.provenance)
        before = tree_bytes(self.store / "designs")
        p = self.points(spec)
        other = store_module.RoundSet(
            "r-c", proposed_design(spec, "r-c", [p["F2"], p["F3"]], 13), stored.provenance
        )
        sets = [*self.round_sets(spec)[:2], other]
        with self.assertRaises(SobolDesignError) as caught:
            self.run_round(spec, sets)
        error = caught.exception
        self.assertIsInstance(error, store_module.RoundSetError)
        self.assertEqual(error.set_name, "r-c")
        self.assertIsInstance(error.__cause__, SobolDesignError)
        self.assertEqual(str(error), str(error.__cause__))
        self.assertIn("never overwritten", str(error))
        self.assertEqual(tree_bytes(self.store / "designs"), before)
        self.assertFalse((self.store / "runs").exists())
        self.assertFalse((self.store / "manifest.sha256").exists())
        self.assertFalse((self.store / ".lock").exists())
        self.assertEqual(self.logged_keys(), [])
        result = self.run_round(spec, self.round_sets(spec))
        self.assertEqual(result.status, 0)
        after = tree_bytes(self.store / "designs")
        self.assertEqual({k: v for k, v in after.items() if k.startswith("r-c.")}, before)

    def test_known_bad_a_set_without_a_design_in_a_round_of_two_is_refused_unwritten(self):
        """A set to be resolved from the store (no design) is run alone: beside another set it is
        refused as ``RoundSetError`` naming it, before anything is written (no store directory,
        no hash cache, no set stored, no run). Alone, the same set runs (known-good)."""
        spec = self.spec()
        alone = store_module.RoundSet("test")
        for sets in ([self.round_sets(spec)[0], alone], [alone, self.round_sets(spec)[0]]):
            with self.subTest(order=[entry.name for entry in sets]):
                with self.assertRaises(store_module.RoundSetError) as caught:
                    self.run_round(spec, sets)
                self.assertEqual(caught.exception.set_name, "test")
                self.assertFalse(self.store.exists())
                self.assertEqual(self.logged_keys(), [])
        result = self.run_round(spec, [alone])
        self.assertEqual((result.status, list(result.sets)), (0, ["test"]))
        self.assertEqual(len(self.logged_keys()), 2)

    def test_known_bad_a_name_given_twice_refuses_the_round_unwritten(self):
        """``r-a`` twice (the same design), or ``r-a`` and ``R-A`` (one file on a case-insensitive
        filesystem), refuses the round naming the second, with nothing written."""
        spec = self.spec()
        first = self.round_sets(spec)[0]
        upper = store_module.RoundSet(
            "R-A", proposed_design(spec, "R-A", design_units(spec, first.design), 11), PROVENANCE
        )
        for second in (first, upper):
            with self.subTest(second=second.name):
                with self.assertRaisesRegex(store_module.RoundSetError, "twice in one round") as c:
                    self.run_round(spec, [first, second])
                self.assertEqual(c.exception.set_name, second.name)
                self.assertFalse((self.store / "designs").exists())
                self.assertEqual(self.logged_keys(), [])
                self.assertFalse((self.store / ".lock").exists())

    def test_known_bad_an_interruption_reports_no_set_complete(self):
        """F2 sleeps; once all four runs have started, SIGINT arrives. The round is interrupted:
        every set's status is 2 and ``interrupted`` set (none reported complete), F2's record
        says interrupted, the lock is gone and the SIGINT handler is restored."""
        self.enterContext(real_mimic())
        spec = self.spec()
        keys = self.point_keys(spec)
        self.mode(f"sleep@{keys['F2']}")
        before = signal.getsignal(signal.SIGINT)

        def interrupt():
            deadline = time.monotonic() + 30
            while len(self.logged_keys()) < 4 and time.monotonic() < deadline:
                time.sleep(0.05)
            time.sleep(0.5)
            os.kill(os.getpid(), signal.SIGINT)

        threading.Thread(target=interrupt, daemon=True).start()
        started = time.monotonic()
        result = self.run_round(spec, self.round_sets(spec), workers=4)
        self.assertLess(time.monotonic() - started, 40)
        self.assertTrue(result.interrupted)
        self.assertEqual(result.status, 2)
        for name, run in result.sets.items():
            self.assertEqual((run.status, run.interrupted), (2, True), name)
        self.assertEqual(self.record(keys["F2"])["status"], "interrupted")
        self.assertFalse((self.store / ".lock").exists())
        self.assertIs(signal.getsignal(signal.SIGINT), before)

    def test_the_signal_handlers_are_installed_before_the_lock_and_restored_after_it(self):
        seen = []
        real = store_files_module.StoreLock

        class RecordingLock(real):
            def __enter__(self):
                seen.append(("enter", signal.getsignal(signal.SIGINT)))
                return super().__enter__()

            def __exit__(self, *exc_info):
                super().__exit__(*exc_info)
                seen.append(("exit", signal.getsignal(signal.SIGINT)))

        before = signal.getsignal(signal.SIGINT)
        with (
            mock.patch.object(store_module, "StoreLock", RecordingLock),
            mock.patch.object(store_designs_module, "StoreLock", RecordingLock),
        ):
            self.assertEqual(self.run_round(self.spec(), self.round_sets(self.spec())).status, 0)
        self.assertEqual([event for event, _ in seen], ["enter", "exit"])
        for _, handler in seen:
            self.assertIsNot(handler, before)
            self.assertTrue(callable(handler))
        self.assertIs(signal.getsignal(signal.SIGINT), before)


STORE_MODULES = ("store_files", "store_inputs", "store_designs", "store")
STORE_MAY_IMPORT = {
    "store_files": set(),
    "store_inputs": {"store_files"},
    "store_designs": {"store_files"},
    "store": {"store_files", "store_inputs", "store_designs"},
}


def store_modules_imported(source: str) -> set[str]:
    """The store modules ``source`` imports, in any import form."""
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module == "mimic_bench":
            names = [f"mimic_bench.{alias.name}" for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module]
        else:
            continue
        found.update(n.removeprefix("mimic_bench.") for n in names if n.startswith("mimic_bench."))
    return found & set(STORE_MODULES)


def store_import_violations(sources: dict[str, str]) -> list[tuple[str, str]]:
    """The (module, imported module) pairs among the store modules that the layering forbids."""
    return [
        (name, other)
        for name, source in sources.items()
        for other in sorted(store_modules_imported(source) - STORE_MAY_IMPORT[name])
    ]


class TestLineage(InProcessStoreCase):
    """The store's lineage of binaries: the first writing command writes it, a binary outside it
    is refused before anything is written, its file is read strictly, and the runs of a member
    binary keep the origin's key while each attempt records its own binary."""

    def lineage(self) -> dict:
        return json.loads((self.store / "lineage.json").read_text())

    def binary(self) -> str:
        return sha256((self.root / "mimic").read_bytes())

    def add_member(self, sha256_hex: str) -> None:
        members = read_lineage(self.store).members
        member = {"sha256": sha256_hex, "role": "adopted", "utc": FIXED_UTC}
        write_lineage(self.store, Lineage((*members, member)))

    def test_known_good_the_first_run_writes_the_binary_as_origin(self):
        """An empty store gets the binary as origin, outside the manifest; each attempt records
        the binary. Without its lineage, a store of one executable's runs takes that one."""
        status, out, err = self.command()
        self.assertEqual(status, 0, out + err)
        [member] = self.lineage()["members"]
        self.assertEqual((member["role"], member["sha256"]), ("origin", self.binary()))
        self.assertIn(f"store lineage: origin {self.binary()[:12]}", out)
        self.assertNotIn("lineage.json", (self.store / "manifest.sha256").read_text())
        for key in self.keys():
            [attempt] = self.record(key)["attempts"]
            self.assertEqual(attempt["executable_sha256"], self.binary())
        (self.store / "lineage.json").unlink()
        status, out, err = self.command()
        self.assertEqual(status, 0, out + err)
        self.assertIn("reused 2", out)
        self.assertEqual([m["sha256"] for m in self.lineage()["members"]], [self.binary()])

    def test_known_bad_no_origin_is_inferred_from_another_or_two_executables(self):
        """Without a lineage, one recorded executable that is not the binary names both and
        ``adopt``; two name each with its count of runs. Each exits 2 before any run and writes
        no lineage."""
        self.assertEqual(self.command()[0], 0)
        (self.store / "lineage.json").unlink()
        origin, runs = self.binary(), self.runs_logged()
        rebuilt = rebuild_fake_mimic(self.root)
        status, out, err = self.command()
        self.assertEqual(status, 2, out + err)
        for fragment in (origin[:12], rebuilt[:12], "`adopt`"):
            self.assertIn(fragment, err)
        path = self.store / "runs" / self.keys()[0] / "record.json"
        record = json.loads(path.read_text())
        record["key_fields"]["executable_sha256"] = rebuilt
        path.write_text(json.dumps(record))
        status, out, err = self.command()
        self.assertEqual(status, 2, out + err)
        self.assertIn(f"{origin}: 1 run(s)", err)
        self.assertIn(f"{rebuilt}: 1 run(s)", err)
        self.assertFalse((self.store / "lineage.json").exists())
        self.assertEqual(self.runs_logged(), runs)

    def test_known_bad_an_unreadable_record_leaves_the_origin_unknown(self):
        """Without a lineage, a record that cannot be read (mode 0) is named and nothing is
        written or run."""
        if os.geteuid() == 0:
            self.skipTest("root reads a mode-0 file")
        self.assertEqual(self.command()[0], 0)
        (self.store / "lineage.json").unlink()
        path = self.store / "runs" / self.keys()[0] / "record.json"
        path.chmod(0)
        self.addCleanup(path.chmod, 0o644)
        runs = self.runs_logged()
        status, out, err = self.command()
        self.assertEqual(status, 2, out + err)
        self.assertIn(f"{UNREADABLE_RECORD}: {path}", err)
        self.assertFalse((self.store / "lineage.json").exists())
        self.assertEqual(self.runs_logged(), runs)

    def test_known_bad_a_runs_directory_that_cannot_be_listed_is_no_empty_store(self):
        """Without a lineage, ``runs/`` a link whose target is missing is refused naming it; no
        lineage is written, so a rebuilt binary is never published as origin."""
        self.store.mkdir(parents=True)
        (self.store / "runs").symlink_to(self.base / "gone")
        status, out, err = self.command()
        self.assertEqual(status, 2, out + err)
        self.assertIn(f"{self.store / 'runs'}: a link whose target is missing", err)
        self.assertFalse((self.store / "lineage.json").exists())
        self.assertEqual(self.runs_logged(), 0)

    def test_known_bad_entries_under_runs_whose_type_is_unknown_refuse(self):
        """Without a lineage, ``runs/`` at mode 0o644 (listable, its entries not inspectable) is
        not read as empty: exit 2 naming an entry, no lineage written, nothing run."""
        if os.geteuid() == 0:
            self.skipTest("root inspects a mode-0o644 directory's entries")
        self.assertEqual(self.command()[0], 0)
        (self.store / "lineage.json").unlink()
        runs = self.store / "runs"
        runs.chmod(0o644)
        self.addCleanup(runs.chmod, 0o755)
        logged = self.runs_logged()
        status, out, err = self.command()
        self.assertEqual(status, 2, out + err)
        self.assertIn(f"{runs}/", err)
        self.assertIn("cannot inspect an entry of the store's runs", err)
        self.assertFalse((self.store / "lineage.json").exists())
        self.assertEqual(self.runs_logged(), logged)

    def test_a_hidden_or_non_directory_entry_under_runs_is_no_run(self):
        """``runs/.DS_Store`` and a stray file are skipped, as every other scan skips them: the
        store's one recorded executable is still the origin."""
        self.assertEqual(self.command()[0], 0)
        (self.store / "lineage.json").unlink()
        (self.store / "runs" / ".DS_Store").write_bytes(b"\0")
        (self.store / "runs" / "notes.txt").write_text("not a run")
        status, out, err = self.command()
        self.assertEqual(status, 0, out + err)
        self.assertIn("reused 2", out)
        self.assertEqual([m["sha256"] for m in self.lineage()["members"]], [self.binary()])

    def test_known_bad_a_binary_outside_the_lineage_writes_nothing(self):
        """A binary that is not a member is refused naming both hashes' 12 digits and ``adopt``,
        before any design or run is written."""
        self.store.mkdir(parents=True)
        origin = "a" * 64
        write_lineage(self.store, Lineage(({"sha256": origin, "role": "origin", "utc": "t"},)))
        status, out, err = self.command()
        self.assertEqual(status, 2, out + err)
        for fragment in (self.binary()[:12], origin[:12], "`adopt`"):
            self.assertIn(fragment, err)
        self.assertFalse((self.store / "designs").exists())
        self.assertFalse((self.store / "runs").exists())
        self.assertEqual(self.runs_logged(), 0)

    def test_known_bad_a_malformed_lineage_is_refused_naming_the_field(self):
        """Each malformed form is a StoreError naming the file and the field."""
        a, b = "a" * 64, "b" * 64
        origin = {"sha256": a, "role": "origin", "utc": "t"}
        adopted = {"sha256": b, "role": "adopted", "utc": "t"}
        cases = (
            ("{", "cannot read"),
            ([origin], "the document"),
            ({"format_version": 2, "members": [origin]}, "format_version"),
            ({"format_version": True, "members": [origin]}, "format_version"),
            ({"format_version": 1, "members": []}, "members"),
            ({"format_version": 1, "members": [adopted]}, "members[0].role"),
            ({"format_version": 1, "members": [origin, {**adopted, "role": "origin"}]}, "[1].role"),
            ({"format_version": 1, "members": [{**origin, "sha256": a.upper()}]}, "[0].sha256"),
            ({"format_version": 1, "members": [origin, {**adopted, "sha256": a}]}, "[1].sha256"),
        )
        self.store.mkdir(parents=True)
        path = self.store / "lineage.json"
        for document, field in cases:
            with self.subTest(field=field):
                path.write_text(document if isinstance(document, str) else json.dumps(document))
                with self.assertRaises(StoreError) as caught:
                    read_lineage(self.store)
                self.assertIn(str(path), str(caught.exception))
                self.assertIn(field, str(caught.exception))
        path.write_text(json.dumps({"format_version": 1, "members": [origin, adopted]}))
        self.assertEqual(read_lineage(self.store).origin, a)

    def test_known_good_two_member_binaries_of_different_commits_do_not_halt(self):
        """A member binary reporting another commit runs a new key: its attempt records its own
        binary, its key the origin's, and the stored keys are reused."""
        self.assertEqual(self.command()[0], 0)
        origin = self.binary()
        rebuilt = rebuild_fake_mimic(self.root)
        self.add_member(rebuilt)
        self.mode(f"commit={'1' * 40}")
        write_proposed_design(self.spec(), "fresh", [FRESH_POINT])
        stored = set(self.keys())
        status, out, err = self.command(set_name="fresh")
        self.assertEqual(status, 0, out + err)
        [key] = set(self.keys()) - stored
        record = self.record(key)
        self.assertEqual(record["attempts"][-1]["executable_sha256"], rebuilt)
        self.assertEqual(record["key_fields"]["executable_sha256"], origin)
        self.assertEqual(record["git_commit"], "1" * 40)
        status, out, err = self.command()
        self.assertEqual(status, 0, out + err)
        self.assertIn("reused 2", out)

    def test_known_bad_a_legacy_attempt_is_the_origins_build(self):
        """An attempt recorded without the field is attributed to the origin: the origin binary
        reporting another commit halts the command."""
        self.assertEqual(self.command()[0], 0)
        for key in self.keys():
            path = self.store / "runs" / key / "record.json"
            record = json.loads(path.read_text())
            for attempt in record["attempts"]:
                attempt.pop("executable_sha256")
            path.write_text(json.dumps(record))
        self.mode(f"commit={'1' * 40}")
        write_proposed_design(self.spec(), "fresh", [FRESH_POINT])
        stored = set(self.keys())
        status, out, err = self.command(set_name="fresh")
        self.assertEqual(status, 2, out + err)
        [key] = set(self.keys()) - stored
        self.assertIn(f"error: run {key} recorded git commit '{'1' * 40}'", out)


class TestStoreImportGraph(unittest.TestCase):
    """The store's four modules import one way only, so none can start a cycle."""

    def sources(self):
        directory = Path(store_module.__file__).parent
        return {name: (directory / f"{name}.py").read_text() for name in STORE_MODULES}

    def test_known_good_the_four_modules_import_only_downward(self):
        self.assertEqual(store_import_violations(self.sources()), [])

    def test_known_bad_store_files_importing_store_designs_is_flagged(self):
        sources = {**self.sources(), "store_files": "from mimic_bench import store_designs\n"}
        self.assertEqual(store_import_violations(sources), [("store_files", "store_designs")])
        sources["store_files"] = "from mimic_bench.store_inputs import prepare_inputs\n"
        self.assertEqual(store_import_violations(sources), [("store_files", "store_inputs")])

    def test_no_module_binds_the_clock_by_a_from_import(self):
        """A test patches ``store_files._utc_now`` once, so every reader looks it up there."""
        for path in sorted(Path(store_module.__file__).parent.glob("*.py")):
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.ImportFrom):
                    self.assertNotIn("_utc_now", [alias.name for alias in node.names], path.name)


class TestInProcessMimic(StoreCase):
    """The in-process runner (:func:`common.in_process_mimic`) on a fake root: a halted runner
    starts no run, an exception is a non-zero return code, a sleeping root is refused, and an
    executable that is not a fake is launched for real."""

    def start(self, runner, executable: str = "./mimic"):
        """``runner.start`` of the fake root's run file, its log in the root's ``start.log``."""
        run_file = self.base / "run.yaml"
        with (self.root / "start.log").open("wb") as log:
            return runner.start(
                [executable, "-q", str(run_file)],
                cwd=self.root,
                stdout=log,
                stderr=subprocess.STDOUT,
            )

    def test_a_halted_runner_starts_no_fake_run(self):
        runner = CaptureRunner()
        runner.halt("stopped", kill=False)
        with (
            in_process_mimic(),
            mock.patch.object(common, "run_fake_mimic") as fake,
            mock.patch.object(subprocess, "Popen") as popen,
        ):
            self.assertIsNone(self.start(runner))
        fake.assert_not_called()
        popen.assert_not_called()
        self.assertEqual(self.runs_logged(), 0)

    def test_an_exception_in_the_fake_is_a_non_zero_return_code(self):
        runner = CaptureRunner()
        with (
            in_process_mimic(),
            mock.patch.object(common, "run_fake_mimic", side_effect=KeyError("run")),
        ):
            process = self.start(runner)
        self.assertNotEqual(process.returncode, 0)
        self.assertEqual(process.wait(timeout=1), process.returncode)
        self.assertIn("KeyError", (self.root / "start.log").read_text())
        self.assertEqual(runner._running, set())

    def test_a_root_that_sleeps_is_refused(self):
        for mode in ("sleep", "sleep@abc"):
            with self.subTest(mode=mode):
                self.mode(mode)
                with in_process_mimic(), self.assertRaises(RuntimeError):
                    self.start(CaptureRunner())
                self.assertEqual(self.runs_logged(), 0)

    def test_an_executable_that_is_not_a_fake_is_launched_for_real(self):
        script = self.root / "other"
        script.write_text("#!/bin/sh\nexit 7\n")
        script.chmod(0o755)
        runner = CaptureRunner()
        with in_process_mimic():
            process = self.start(runner, "./other")
        self.assertEqual(process.wait(timeout=30), 7)
        self.assertIsInstance(process, subprocess.Popen)


class TestStoreWithMimic(unittest.TestCase):
    """A two-run store on mini-Millennium with this repository's ``./mimic``, then full reuse."""

    @classmethod
    def setUpClass(cls):
        cls.root = require_mimic_executable()
        cls.base = class_tmp_path(cls)
        cls._probe()

    @classmethod
    def _probe(cls):
        """Run the template once on one tree file; skip when the executable was built for
        another model or simulation."""
        spec = load_calibration_spec(MINI_SPEC, cls.root)
        template = yaml.load(spec.template.read_text(), Loader=yaml.BaseLoader)
        output = cls.base / "probe"
        template["output"]["output_directory"] = str(output)
        template["output"]["snapshot_list"] = ["63"]
        template["input"] = {"first_file": "0", "last_file": "0"}
        run_file = cls.base / "probe.yaml"
        run_file.write_text(dump_calibration_run_file(template))
        result = subprocess.run(
            ["./mimic", "-q", str(run_file)],
            cwd=cls.root,
            capture_output=True,
            text=True,
            timeout=600,
            check=False,
        )
        log = result.stdout + result.stderr
        if result.returncode != 0:
            if "this executable was built" in log:
                raise unittest.SkipTest(
                    f"./mimic was built for another model or simulation: {log.strip()[-300:]}"
                )
            raise AssertionError(f"the probe run failed (exit {result.returncode}): {log[-2000:]}")
        with h5py.File(output / "model.hdf5", "r") as handle:
            attributes = handle["RunProperties"].attrs
            # Mimic writes each string attribute as a one-element array of bytes.
            found = tuple(
                np.asarray(attributes[name]).reshape(-1)[0].decode()
                for name in ("ModelName", "SimulationName")
            )
        if found != ("sage16", "mini-millennium"):
            raise unittest.SkipTest(f"./mimic was built for {found}, not sage16/mini-millennium")

    def test_a_two_run_store_verifies_reduces_and_is_reused(self):
        raw = raw_mini_spec()
        store = self.base / "store"
        raw["store"] = str(store)
        spec_path = self.base / "spec.yaml"
        spec_path.write_text(yaml.safe_dump(raw, sort_keys=False))
        arguments = ["run", "--spec", str(spec_path), "--set", "test", "--workers", "2"]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = cli.main(arguments)
        self.assertEqual(status, 0, out.getvalue())
        self.assertIn("reused 0, reduced from kept output 0, run 2, failed 0", out.getvalue())
        keys = sorted(p.name for p in (store / "runs").iterdir())
        self.assertEqual(len(keys), 2)
        spec = load_calibration_spec(spec_path, self.root)
        identity = reducer_set_identity(spec, load_mimic_helpers(self.root))
        design = parse_sobol_design(store / "designs" / "test.csv")
        for key in keys:
            record = json.loads((store / "runs" / key / "record.json").read_text())
            self.assertEqual(record["status"], "verified", record)
            self.assertEqual((record["hubble_h"], record["box_size"]), (0.73, 62.5))
            self.assertIsNotNone(record["git_commit"])
            self.assertIn(record["rows"][0][1], [row.row_id for row in design.rows])
            reduction = json.loads(
                (store / "runs" / key / "reductions" / f"{identity}.json").read_text()
            )
            self.assertEqual(reduction["run"]["first_file"], 0)
            self.assertEqual(reduction["run"]["last_file"], 7)
            self.assertGreater(sum(reduction["statistics"]["smf_z0"]["counts"]), 0)
            self.assertEqual(len(reduction["statistics"]["sfrd"]["density"]), 7)
            self.assertTrue(all(d > 0 for d in reduction["statistics"]["sfrd"]["density"]))
            run_text = (store / "runs" / key / "run.yaml").read_text()
            self.assertNotIn("InertControl", run_text)
            self.assertFalse((store / "output" / key).exists())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = cli.main(arguments)
        self.assertEqual(status, 0, out.getvalue())
        self.assertIn("reused 2, reduced from kept output 0, run 0, failed 0", out.getvalue())


if __name__ == "__main__":
    unittest.main()
