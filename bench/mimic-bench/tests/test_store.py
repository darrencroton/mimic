"""The run store and the ``run`` command: keys, layout, reuse, re-runs, keep, checks and exits.

Without Mimic, every test runs against a fake Mimic root (:func:`common.fake_mimic_root` carrying
the test calibration spec ``tests/specs/mini-store-test.yaml``: its template, the package's
parameter ranges, the simulation's metadata and scale-factor list, the observation tables and an
empty tree file for each file of the box), whose ``./mimic`` (:func:`common.run_fake_mimic`)
writes a synthetic output that verifies, one line per run in a log the tests count. A mode file
makes it misbehave (exit 1, a wrong parameter MD5, an unsupported unit label, another commit, a
touched tree file, a sleep), so each rule of :mod:`mimic_bench.store` is shown.

With Mimic, :class:`TestStoreWithMimic` fills a two-run store on mini-Millennium with this
repository's ``./mimic`` and runs the command again to show both runs reused. It skips, with the
reason, when ``./mimic`` or the tree files are absent, or when a probe run shows the executable
was built for another model or simulation.
"""

import contextlib
import hashlib
import io
import json
import math
import os
import signal
import subprocess
import sys
import threading
import time
import unittest
import warnings
from pathlib import Path
from unittest import mock

import h5py
import numpy as np
import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.cli as cli  # noqa: E402
import mimic_bench.environment as environment_module  # noqa: E402
import mimic_bench.store as store_module  # noqa: E402
from common import (  # noqa: E402
    FAKE_COMMIT,
    FAKE_MIMIC_MODE,
    FAKE_MIMIC_RUNS,
    MALFORMED_ATTEMPTS,
    class_tmp_path,
    design_units,
    fake_calibration_mimic_script,
    fake_mimic_root,
    malform_record,
    require_mimic_executable,
    tmp_path,
    use_horizontal_fixture,
    write_proposed_design,
)
from mimic_bench.calibration_spec import load_calibration_spec  # noqa: E402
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
from mimic_bench.store import (  # noqa: E402
    INPUTS_HASH_CACHE,
    MALFORMED_RECORD,
    OUTPUT_PLACEHOLDER,
    SET_NAME_PATTERN,
    StoreLock,
    StoreLockedError,
    key_fields,
    plan_runs,
    run_key,
    store_proposed_design,
    stored_design,
    verify_stored_run,
)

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
        inputs = store_module.prepare_inputs(spec).inputs_sha256
        return plan_runs(spec, template, sobol_design(spec, "test"), executable, inputs)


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


class TestStoreRules(StoreCase):
    """Layout, reuse, re-runs, deletion and keep."""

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
        """One flat manifest in manifest.py's line format, each digest the file's SHA-256."""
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

        with mock.patch.object(store_module, "_run_locked", interrupted):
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
        for key in self.keys():
            self.assertEqual(self.record(key)["status"], "interrupted")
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
        with mock.patch.object(store_module.scipy, "__version__", "0.0-test"):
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
                with mock.patch.object(store_module.os, "fdopen", fdopen):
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

        manifest = store_module.StoreManifest(self.store)
        with mock.patch.object(Path, "read_bytes", read_bytes):
            manifest.write()
        listed = (self.store / "manifest.sha256").read_text()
        self.assertNotIn(f"runs/{key}/mimic.log", listed)
        self.assertIn(f"runs/{key}/record.json", listed)

    def test_the_signal_handlers_are_installed_before_the_lock_and_restored_after_it(self):
        seen = []
        real = store_module.StoreLock

        class RecordingLock(real):
            def __enter__(self):
                seen.append(("enter", signal.getsignal(signal.SIGINT)))
                return super().__enter__()

            def __exit__(self, *exc_info):
                super().__exit__(*exc_info)
                seen.append(("exit", signal.getsignal(signal.SIGINT)))

        before = signal.getsignal(signal.SIGINT)
        with mock.patch.object(store_module, "StoreLock", RecordingLock):
            self.assertEqual(self.command()[0], 0)
        self.assertEqual([event for event, _ in seen], ["enter", "exit"])
        for _, handler in seen:
            self.assertIsNot(handler, before)
            self.assertTrue(callable(handler))
        self.assertIs(signal.getsignal(signal.SIGINT), before)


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
        inputs = store_module.prepare_inputs(self.spec())
        self.assertEqual(dict(inputs.tree_sha256), document["tree_files"])
        self.assertEqual(inputs.inputs_sha256, expected)
        # Known-bad: the two non-empty files' digests swapped give another digest.
        swapped = dict(document["tree_files"])
        swapped["trees_063.1"], swapped["trees_063.6"] = (
            swapped["trees_063.6"],
            swapped["trees_063.1"],
        )
        self.assertNotEqual(
            store_module.inputs_digest(swapped, document["scale_factors"]), expected
        )
        self.assertEqual(
            store_module.inputs_digest(document["tree_files"], document["scale_factors"]),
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
            store_module.StoreError,
            r"trees_063\.3: 1 of the 8 tree files the runs read \(lhalo_binary files 0-7\) are "
            r"absent$",
        ):
            store_module.prepare_inputs(self.spec())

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
        expected = store_module.prepare_inputs(self.spec()).inputs_sha256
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
        cached = store_module.prepare_inputs(self.spec(), self.store / INPUTS_HASH_CACHE)
        status = tree.stat()
        tree.write_bytes(b"b")
        os.utime(tree, ns=(status.st_atime_ns, status.st_mtime_ns))
        status, out, _ = self.command()
        self.assertEqual(status, 0, out)
        self.assertIn("reused 2", out)
        self.assertEqual(
            store_module.prepare_inputs(self.spec(), self.store / INPUTS_HASH_CACHE).inputs_sha256,
            cached.inputs_sha256,
        )
        self.assertNotEqual(
            store_module.prepare_inputs(self.spec()).inputs_sha256, cached.inputs_sha256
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
        inputs = store_module.prepare_inputs(self.loaded, cache)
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
        with mock.patch.object(store_module, "_sha256_file", side_effect=AssertionError("read")):
            again = store_module.prepare_inputs(self.loaded, cache)
        self.assertEqual(again.inputs_sha256, expected)

    def test_a_changed_snapshot_file_changes_inputs_sha256(self):
        """Known-bad: one byte appended to snapshot_002.h5 gives another ``inputs_sha256``, and
        the tree-file check names the file when it changes after the inputs were read."""
        before = store_module.prepare_inputs(self.loaded)
        snapshot = self.trees / "snapshot_002.h5"
        snapshot.write_bytes(snapshot.read_bytes() + b"\0")
        self.assertEqual(store_module.changed_store_inputs(before), [str(snapshot)])
        after = store_module.prepare_inputs(self.loaded)
        self.assertNotEqual(after.inputs_sha256, before.inputs_sha256)
        self.assertNotEqual(
            after.tree_sha256["snapshot_002.h5"], before.tree_sha256["snapshot_002.h5"]
        )

    def test_a_changed_forests_h5_does_not_change_inputs_sha256(self):
        """Known-good: the reader never opens forests.h5, so changing it changes neither
        ``inputs_sha256`` nor the tree-file check."""
        before = store_module.prepare_inputs(self.loaded)
        forests = self.trees / "forests.h5"
        forests.write_bytes(forests.read_bytes() + b"\0")
        self.assertEqual(store_module.changed_store_inputs(before), [])
        self.assertEqual(
            store_module.prepare_inputs(self.loaded).inputs_sha256, before.inputs_sha256
        )

    def test_an_absent_snapshot_file_is_refused(self):
        """Known-bad: the reader would stop at a missing snapshot file; the store refuses first."""
        (self.trees / "snapshot_004.h5").unlink()
        with self.assertRaisesRegex(
            store_module.StoreError,
            r"snapshot_004\.h5: 1 of the 5 tree files the runs read \(horizontal_hdf5\) are absent",
        ):
            store_module.prepare_inputs(self.loaded)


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
    the command exiting 2; a record that cannot be read at all stays a partial run, cleared and
    run (test_a_leftover_output_and_a_partial_run_directory_are_replaced)."""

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
                self.assertIsNotNone(store_module.attempts_problem(record))
                self.assertIsNone(store_module.latest_status(record))
                self.assertFalse(store_module.StoreCommand._run_passed(record))
                command = mock.Mock(identity="i")
                self.assertTrue(store_module.StoreCommand.failed_here(command, record))
        good = {"attempts": [{"status": "verified", "failures": []}]}
        self.assertIsNone(store_module.attempts_problem(good))
        self.assertEqual(store_module.latest_status(good), "verified")


class TestFailedKeys(StoreCase):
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
        """An interrupted store leaves ``<set>.csv`` without ``<set>.json``. Storing the same set
        again writes the JSON (byte for byte the one a full store writes) and the resolver accepts
        the set; a CSV left equal in value but not in the store's form (one value rewritten in
        another notation) is refused, and nothing is written."""
        self.store_set()
        csv_path, json_path = self.paths()
        stored_csv, stored_json = csv_path.read_bytes(), json_path.read_bytes()
        json_path.unlink()
        self.store_set()
        self.assertEqual((csv_path.read_bytes(), json_path.read_bytes()), (stored_csv, stored_json))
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

    def test_run_set_on_a_proposed_set_gives_the_spec_sets_keys(self):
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
        self.assertIn("set prop, 2 rows, 2 runs", out)
        self.assertIn("reused 2", out)
        self.assertEqual((self.keys(), self.runs_logged()), (keys, 2))
        spec = self.spec()
        template = parse_template(spec.template.read_bytes(), spec.template)
        executable = sha256((self.root / "mimic").read_bytes())
        inputs = store_module.prepare_inputs(spec).inputs_sha256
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
        parsed = parse_sobol_design(path)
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
