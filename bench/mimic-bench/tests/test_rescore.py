"""Rescoring (:mod:`mimic_bench.rescore`): the stored runs compatible with a second fit definition
scored by it, the best chosen and labelled, the others counted by reason, and no run started.

The store is built once, on a fake Mimic root (:func:`common.fake_mimic_root`) carrying the test
spec ``tests/specs/mini-store-test.yaml`` (files 0-7, SubSteps in [10, 20], the template's 10):

* ``train``, 12 runs, six at SubSteps 10 and six above it, on which the emulator is fitted (those
  not at SubSteps 10 are incompatible: another SubSteps);
* ``cand``, three runs A, B and C at SubSteps 10 whose stored ``smf_z0`` values at the bins
  centred on 9.55 and 10.05 are rewritten to ``z_k + a_k sqrt(D_k)``, ``D_k = sigma_obs_k^2 +
  sigma_disc^2 + V_k`` (``V_k = LOG10E^2 / count``, count 10^6), so each column's chi^2 is
  ``a_k^2`` (:data:`CANDIDATES`);
* one run each with another executable (the store's lineage then rewritten to name the test's own
  binary as its origin, as a store that holds a stranger's run), other tree-file bytes, another
  held-fixed template value (``GlobalBaryonFraction``), another box (files 0-3), a reduction only
  under another reducer set (the spec's smf_z0 of ``BulgeMass``), a failed run, and a compatible
  run whose stored smf_z0 reduction its column transform cannot read (one count for 50 columns: an
  ``ExtensionError``, caught and counted, the scan going on); and a run directory whose record is
  not JSON.

Worked by hand, with A = (1, 1), B = (0.5, 2) and C = (1.5, 0.5):

* under F1 (weight 1, both bins): A 1 + 1 = 2, B 0.25 + 4 = 4.25, C 2.25 + 0.25 = 2.5, so A, 2;
* under F2 (weight 2, the 10.05 bin only): A 2 x 1 = 2, B 2 x 4 = 8, C 2 x 0.25 = 0.5, so C,
  0.5, consistent (its one I is 0.5, below the cut 3).

The fake runs' own values lie far from the targets, so they score far above both (asserted).
"""

import contextlib
import copy
import dataclasses
import io
import json
import math
import os
import re
import sys
import unittest
from unittest import mock

import numpy as np
import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.cli as cli  # noqa: E402
import mimic_bench.region as region_module  # noqa: E402
import mimic_bench.rescore as rescore_module  # noqa: E402
from common import (  # noqa: E402
    FAKE_MIMIC_MODE,
    FAKE_MIMIC_RUNS,
    MALFORMED_ATTEMPTS,
    class_tmp_path,
    fake_calibration_mimic_script,
    fake_mimic_root,
    in_process_mimic,
    malform_record,
    rebuild_fake_mimic,
    run_named_set,
    write_proposed_design,
)
from fixtures import CRITERION, raw_mini_spec, write_gate_record  # noqa: E402
from mimic_bench.calibration_spec import load_calibration_spec, with_box  # noqa: E402
from mimic_bench.fit_definition import load_fit_definition  # noqa: E402
from mimic_bench.multi_emulator import emulate_command  # noqa: E402
from mimic_bench.provenance import sha256_bytes  # noqa: E402
from mimic_bench.reduction import reducer_set_identity  # noqa: E402
from mimic_bench.rescore import (  # noqa: E402
    NO_RECORD,
    OTHER_BOX,
    OTHER_EXECUTABLE,
    OTHER_HELD_FIXED,
    OTHER_INPUTS,
    OTHER_KEY,
    OTHER_RUN_FILE,
    OTHER_RUN_INPUTS,
    OTHER_SUBSTEPS,
)
from mimic_bench.runfile import parse_template  # noqa: E402
from mimic_bench.statistic_columns import LOG10E  # noqa: E402
from mimic_bench.statistics import load_mimic_helpers  # noqa: E402
from mimic_bench.store import MALFORMED_RECORD  # noqa: E402
from mimic_bench.store import KEY_DIFFERS, differing_key_fields, read_record, row_parameters
from mimic_bench.store_designs import stored_design
from mimic_bench.store_files import StoreLock
from mimic_bench.store_inputs import (
    Lineage,
    prepare_inputs,
    read_lineage,
    run_time_inputs,
    write_lineage,
)
from mimic_bench.training import run_columns  # noqa: E402

TABLE_LINEAR = {"kind": "table_linear", "column": "sigma_phi"}
SIGMA_DISC = 0.1
COUNT = 1.0e6
CENTRES = (9.55, 10.05)

CANDIDATES = {"A": (1.0, 1.0), "B": (0.5, 2.0), "C": (1.5, 0.5)}
"""Each candidate's residual in units of its denominator at the 9.55 and 10.05 bins."""

SUBSTEPS = 10
"""The template's SubSteps, which the rescore resolves by default."""

SAVED_EMULATOR = re.compile(r"emulator ([0-9a-f]{64}) \(")


def fit_of(centres, weight) -> dict:
    return {
        "name": f"fit {weight}",
        "statistics": [
            {
                "name": "smf_z0",
                "weight": weight,
                "sigma_disc": SIGMA_DISC,
                "error_model": TABLE_LINEAR,
                "mask": {"centres": list(centres)},
            }
        ],
        "implausibility_cut": 3,
    }


def at_substeps_10(rng, rows: int) -> list:
    """``rows`` unit points of the 13 searched parameters, the drawn SubSteps coordinate 0 (10)."""
    return [[*rng.random(13).tolist(), 0.0] for _ in range(rows)]


class RescoreCase(unittest.TestCase):
    """The store of the module docstring, built once; F1 and F2 rescored once."""

    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(in_process_mimic())
        cls.base = class_tmp_path(cls)
        raw = raw_mini_spec()
        raw["store"] = str(cls.base / "store")
        cls.spec_path = cls.base / "spec.yaml"
        cls.spec_path.write_text(yaml.safe_dump(raw, sort_keys=False))
        cls.root = fake_mimic_root(
            cls.base, fake_calibration_mimic_script(), calibration_spec=cls.spec_path
        )
        spec = cls.spec = load_calibration_spec(cls.spec_path, cls.root)
        cls.store = spec.store
        cls.identity = reducer_set_identity(spec, load_mimic_helpers(cls.root))
        rng = np.random.default_rng(5)
        cls.sets = {}

        def run(spec_used, name, points):
            write_proposed_design(spec_used, name, points)
            outcome = run_named_set(spec_used, name, workers=4, report=lambda _: None)
            cls.sets[name] = [key for _, key in outcome.rows]
            return outcome

        # Another executable.
        executable = cls.root / "mimic"
        script = executable.read_text()
        executable.write_text(script + "# another build\n")
        run(spec, "v-exe", at_substeps_10(rng, 1))
        executable.write_text(script)
        origin = {"sha256": sha256_bytes(script.encode()), "role": "origin", "utc": "t"}
        write_lineage(cls.store, Lineage((origin,)))
        # Other tree-file bytes (restored after the run).
        inputs = prepare_inputs(spec)
        tree = inputs.tree_directory / sorted(inputs.trees["files"])[0]
        tree.write_bytes(b"x")
        run(spec, "v-inputs", at_substeps_10(rng, 1))
        tree.write_bytes(b"")
        # Another held-fixed template value (restored after the run).
        template = spec.template.read_text()
        assert template.count("GlobalBaryonFraction: 0.17") == 1
        spec.template.write_text(
            template.replace("GlobalBaryonFraction: 0.17", "GlobalBaryonFraction: 0.18")
        )
        run(spec, "v-held", at_substeps_10(rng, 1))
        spec.template.write_text(template)
        # Another box.
        run(with_box(spec, 0, 3), "v-box", at_substeps_10(rng, 1))
        # A reduction under another reducer set only: the same run file, smf_z0 of BulgeMass.
        other = copy.deepcopy(raw)
        other["statistics"][0]["property"] = "BulgeMass"
        other_path = cls.base / "other-edges.yaml"
        other_path.write_text(yaml.safe_dump(other, sort_keys=False))
        run(load_calibration_spec(other_path, cls.root), "v-reducer", at_substeps_10(rng, 1))
        # A failed run.
        (cls.root / FAKE_MIMIC_MODE).write_text("exit1")
        run(spec, "v-fail", at_substeps_10(rng, 1))
        (cls.root / FAKE_MIMIC_MODE).unlink()
        # The training runs, at drawn SubSteps, and the emulator.
        drawn = [0.0] * 6 + rng.uniform(0.3, 1.0, 6).tolist()  # SubSteps 10, then 12 to 20
        points = [[*rng.random(13).tolist(), u] for u in drawn]
        outcome = run(spec, "train", points)
        assert outcome.status == 0
        with StoreLock(cls.store):
            design = stored_design(spec, cls.store, "train")
        cls.train_at_10 = [
            key
            for row, key in zip(design.rows, cls.sets["train"], strict=True)
            if int(row.value("SubSteps")) == SUBSTEPS
        ]
        assert len(cls.train_at_10) == 6
        lines = []
        status = emulate_command(
            cls.spec_path, cls.root, ["train"], restarts=0, report=lines.append
        )
        assert status == 0, lines
        cls.emulator = next(m.group(1) for m in map(SAVED_EMULATOR.match, lines) if m)
        # The candidates, their values rewritten.
        outcome = run(spec, "cand", at_substeps_10(rng, 3))
        assert outcome.status == 0
        cls.f1_path = cls.base / "f1.yaml"
        cls.f1_path.write_text(yaml.safe_dump(fit_of(CENTRES, 1), sort_keys=False))
        cls.f2_path = cls.base / "f2.yaml"
        cls.f2_path.write_text(yaml.safe_dump(fit_of(CENTRES[1:], 2), sort_keys=False))
        observed = load_fit_definition(cls.f1_path, spec).observed("smf_z0")
        cls.candidates = dict(zip(CANDIDATES, cls.sets["cand"], strict=True))
        for name, key in cls.candidates.items():
            cls.rewrite(key, observed, CANDIDATES[name])
        # A compatible run whose stored smf_z0 reduction its column transform cannot read.
        outcome = run(spec, "v-transform", at_substeps_10(rng, 1))
        assert outcome.status == 0
        [unreadable] = cls.sets["v-transform"]
        path = cls.store / "runs" / unreadable / "reductions" / f"{cls.identity}.json"
        document = json.loads(path.read_text())
        document["statistics"]["smf_z0"]["counts"] = [1.0]
        path.write_text(json.dumps(document, indent=2))
        # A run directory whose record is not JSON.
        cls.corrupt = "f" * 64
        (cls.store / "runs" / cls.corrupt).mkdir()
        (cls.store / "runs" / cls.corrupt / "record.json").write_text("not json")

        cls.logged = cls.runs_logged()
        cls.f2 = cls.rescore(cls.f2_path)
        cls.f1 = cls.rescore(cls.f1_path)

    @classmethod
    def rewrite(cls, key, observed, residuals):
        """Set the run's smf_z0 value at each observed column to z + a sqrt(D) (count 10^6)."""
        path = cls.store / "runs" / key / "reductions" / f"{cls.identity}.json"
        document = json.loads(path.read_text())
        with StoreLock(cls.store):
            labels = [
                c.label
                for c in run_columns(cls.spec, cls.store, key, ["smf_z0"]).statistics["smf_z0"]
            ]
        entry = document["statistics"]["smf_z0"]
        for column, a in zip(observed, residuals, strict=True):
            index = labels.index(column.column.label)
            denominator = column.sigma**2 + SIGMA_DISC**2 + LOG10E**2 / COUNT
            entry["counts"][index] = COUNT
            entry["phi"][index] = 10.0 ** (column.value + a * math.sqrt(denominator))
        path.write_text(json.dumps(document, indent=2))

    @classmethod
    def runs_logged(cls) -> int:
        path = cls.root / FAKE_MIMIC_RUNS
        return len(path.read_text().splitlines()) if path.exists() else 0

    @classmethod
    def main(cls, *argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cli, "REPO_ROOT", cls.root):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                status = cli.main(list(argv))
        return status, out.getvalue(), err.getvalue()

    @classmethod
    def rescore(cls, fit_path, *arguments):
        argv = ["rescore", "--spec", str(cls.spec_path), "--fit", str(fit_path)]
        argv += ["--emulator", cls.emulator, "--n", "256", *arguments]
        status, out, err = cls.main(*argv)
        assert status == 0, err + out
        fit = load_fit_definition(fit_path, cls.spec)
        path = cls.store / "rescores" / fit.identity / "rescore.json"
        return {"out": out, "path": path, "document": json.loads(path.read_text()), "fit": fit}

    def stored_runs(self) -> int:
        return sum(
            1 for path in (self.store / "runs").iterdir() if (path / "record.json").is_file()
        )


class TestRescore(RescoreCase):
    def test_known_good_the_hand_worked_best_under_f2(self):
        document = self.f2["document"]
        best = document["best"]
        self.assertEqual(best["key"], self.candidates["C"])
        self.assertAlmostEqual(best["score"], 0.5, places=9)  # 2 x 0.5^2
        self.assertEqual(best["label"], "consistent")
        self.assertAlmostEqual(best["consistency"]["second_largest"], 0.5, places=9)
        scores = {c["key"]: c["score"] for c in document["candidates"]["runs"]}
        self.assertAlmostEqual(scores[self.candidates["A"]], 2.0, places=9)  # 2 x 1^2
        self.assertAlmostEqual(scores[self.candidates["B"]], 8.0, places=9)  # 2 x 2^2
        for key in self.train_at_10:
            self.assertGreater(scores[key], 8.0)
        [entry] = [c for c in document["candidates"]["runs"] if c["key"] == best["key"]]
        self.assertEqual(best["parameters"], entry["parameters"])
        self.assertEqual(
            sorted(best["parameters"]), sorted(p.name for p in self.spec.parameters.searched)
        )
        self.assertIn(f"best: run {self.candidates['C']}, score 0.5", self.f2["out"])

    def test_known_good_the_first_fit_picks_its_own_best(self):
        """The same runs under F1 (both bins, weight 1): A, 1 + 1 = 2."""
        best = self.f1["document"]["best"]
        self.assertEqual(best["key"], self.candidates["A"])
        self.assertAlmostEqual(best["score"], 2.0, places=9)
        scores = {c["key"]: c["score"] for c in self.f1["document"]["candidates"]["runs"]}
        self.assertAlmostEqual(scores[self.candidates["B"]], 4.25, places=9)
        self.assertAlmostEqual(scores[self.candidates["C"]], 2.5, places=9)

    def c_chi2_from_literals(self, sigma_obs: float) -> float:
        """C's chi^2 under F2 (weight 2, the bin [10, 10.1) only) from its stored phi and the
        literal target: weight (log10 phi - z)^2 / (sigma_obs^2 + sigma_disc^2 + V)."""
        key = self.candidates["C"]
        path = self.store / "runs" / key / "reductions" / f"{self.identity}.json"
        stored = json.loads(path.read_text())["statistics"]["smf_z0"]
        index = 30  # stored model edges: declared 10 and 10.1 each - 2 log10 0.73 - 0.26
        shift = -2 * math.log10(0.73) - 0.26
        self.assertAlmostEqual(shift, 0.0133543, places=7)
        edges = stored["edges"][index : index + 2]
        self.assertEqual(
            [round(e, 9) for e in edges], [round(10.0 + shift, 9), round(10.1 + shift, 9)]
        )
        self.assertEqual(stored["counts"][index], 1.0e6)
        y = math.log10(stored["phi"][index])
        z = math.log10(1.8865e-2 * 0.73**3)
        variance = 0.4342944819032518**2 / 1.0e6
        return 2.0 * (y - z) ** 2 / (sigma_obs**2 + 0.1**2 + variance)

    def test_known_good_a_candidates_chi2_from_literal_sigmas(self):
        """C's score under F2 against literal constants, not fit.observed: the bin [10, 10.1) is
        Baldry's row 30 (log10 M 10.05; phi 1.8865e-2 and sigma_phi 2.4624e-3 per (Mpc/h)^3, h^3
        = 0.73^3 = 0.389017 for both), so z = log10(1.8865e-2 x 0.389017) = -2.1343746 and
        sigma_obs = 2.4624e-3 / (1.8865e-2 ln 10) = 0.0566873 (the h^3 cancels); sigma_disc 0.1;
        V = LOG10E^2 / 10^6 = 1.886e-7 (count 10^6). C's stored value is y = log10 phi of its
        reduction; weight 2. The value is 2 x 0.5^2 = 0.5 (C was written 0.5 denominators from
        the target), and the document's score is it."""
        sigma_obs = 2.4624e-3 / (1.8865e-2 * math.log(10.0))
        self.assertEqual(round(sigma_obs, 7), 0.0566873)
        self.assertAlmostEqual(math.log10(1.8865e-2 * 0.73**3), -2.1343746, places=7)
        expected = self.c_chi2_from_literals(sigma_obs)
        self.assertAlmostEqual(expected, 0.5, places=9)
        scores = {c["key"]: c["score"] for c in self.f2["document"]["candidates"]["runs"]}
        self.assertAlmostEqual(scores[self.candidates["C"]], expected, places=9)

    def test_known_bad_a_doubled_sigma_changes_the_chi2(self):
        """sigma_obs doubled (0.1133747): the denominator 0.0032135 + 0.01 + 1.9e-7 = 0.0132136
        becomes 0.0128538 + 0.01 + 1.9e-7 = 0.0228540, so the chi^2 falls to 0.5 x 0.0132136 /
        0.0228540 = 0.289; the document's score is not it."""
        sigma_obs = 2.4624e-3 / (1.8865e-2 * math.log(10.0))
        doubled = self.c_chi2_from_literals(2.0 * sigma_obs)
        self.assertAlmostEqual(doubled, 0.289, places=3)
        scores = {c["key"]: c["score"] for c in self.f2["document"]["candidates"]["runs"]}
        self.assertNotAlmostEqual(scores[self.candidates["C"]], doubled, places=3)

    def test_known_bad_incompatible_runs_counted_by_reason(self):
        document = self.f2["document"]
        candidates = {c["key"] for c in document["candidates"]["runs"]}
        self.assertEqual(candidates, set(self.candidates.values()) | set(self.train_at_10))
        self.assertEqual(document["candidates"]["count"], len(candidates))
        reasons = {e["key"]: e["reason"] for e in document["incompatible"]["runs"]}
        [exe] = self.sets["v-exe"]
        [inputs] = self.sets["v-inputs"]
        [held] = self.sets["v-held"]
        [box] = self.sets["v-box"]
        [reducer] = self.sets["v-reducer"]
        [failed] = self.sets["v-fail"]
        self.assertEqual(reasons[exe], OTHER_EXECUTABLE)
        self.assertEqual(reasons[inputs], OTHER_INPUTS)
        self.assertEqual(reasons[held], OTHER_HELD_FIXED)
        self.assertEqual(reasons[box], OTHER_BOX)
        self.assertEqual(
            reasons[reducer], f"no reduction under the reducer-set identity {self.identity}"
        )
        self.assertRegex(reasons[failed], r"^not verified \(latest attempt \w+\)$")
        self.assertEqual(reasons[self.corrupt], NO_RECORD)
        [unreadable] = self.sets["v-transform"]
        transform = "statistic 'smf_z0': column transform of 'mass_function'"
        self.assertTrue(reasons[unreadable].startswith(transform), reasons[unreadable])
        self.assertIn("columns() raised ValueError: 1 stored values for", reasons[unreadable])
        details = {e["key"]: e["detail"] for e in document["incompatible"]["runs"]}
        self.assertIn("GlobalBaryonFraction '0.18', not '0.17'", details[held])
        other_substeps = [k for k in self.sets["train"] if k not in self.train_at_10]
        for key in other_substeps:
            self.assertEqual(reasons[key], OTHER_SUBSTEPS)
        counts = document["incompatible"]["by_reason"]
        self.assertEqual(counts[OTHER_SUBSTEPS], len(other_substeps))
        for reason in (OTHER_EXECUTABLE, OTHER_INPUTS, OTHER_HELD_FIXED, OTHER_BOX, NO_RECORD):
            self.assertEqual(counts[reason], 1)
        self.assertEqual(counts[reasons[unreadable]], 1)
        self.assertEqual(sum(counts.values()), document["incompatible"]["count"])
        self.assertEqual(
            document["candidates"]["count"] + document["incompatible"]["count"],
            document["store_runs"]["scanned"],
        )

    def test_known_good_the_stores_executable_decides_whatever_the_binary(self):
        """With a rebuilt binary the lineage does not list, the rescore counts the same runs
        compatible and incompatible as the origin's did. Without lineage.json (and the record
        that cannot be read moved aside), runs of two executables are refused (exit 1, naming
        ``adopt`` and a new store, nothing written); with the stranger's run moved aside too, the
        one executable the records carry is the store's."""
        executable = self.root / "mimic"
        script = executable.read_bytes()
        lineage = self.store / "lineage.json"
        recorded = lineage.read_bytes()
        origin = read_lineage(self.store).origin
        self.addCleanup(lineage.write_bytes, recorded)
        self.addCleanup(executable.write_bytes, script)
        rebuild_fake_mimic(self.root)
        before = self.f2["document"]
        document = self.rescore(self.f2_path)["document"]
        for part in ("candidates", "incompatible"):
            self.assertEqual(document[part], before[part])
        lineage.unlink()
        aside = self.base / "aside"
        aside.mkdir()

        def move_aside(key):
            os.rename(self.store / "runs" / key, aside / key)
            self.addCleanup(os.rename, aside / key, self.store / "runs" / key)

        move_aside(self.corrupt)
        written = self.f2["path"].read_bytes()
        argv = ["rescore", "--spec", str(self.spec_path), "--fit", str(self.f2_path)]
        status, out, err = self.main(*argv, "--emulator", self.emulator, "--n", "256")
        self.assertEqual(status, 1, err + out)
        for fragment in (origin, "`adopt`", "new store"):
            self.assertIn(fragment, err)
        self.assertEqual(self.f2["path"].read_bytes(), written)
        move_aside(*self.sets["v-exe"])
        document = self.rescore(self.f2_path)["document"]
        self.assertEqual(document["compatible_with"]["executable_sha256"], origin)
        self.assertEqual(document["candidates"], before["candidates"])
        self.assertFalse(lineage.exists())

    def test_starts_no_run_and_writes_no_region(self):
        document = self.f2["document"]
        runs = document["store_runs"]
        self.assertEqual(runs["before"], runs["after"])
        self.assertEqual(runs["before"], self.stored_runs())
        self.assertEqual(self.runs_logged(), self.logged)
        self.assertFalse((self.store / "regions").exists())
        self.assertFalse((self.store / ".lock").exists())

    def test_records_what_it_rests_on(self):
        document = self.f2["document"]
        fit = self.f2["fit"]
        self.assertEqual(self.f2["path"].parent.name, fit.identity)
        self.assertEqual(document["fit_definition"]["identity"], fit.identity)
        self.assertEqual(document["emulator"], self.emulator)
        self.assertRegex(document["training"]["identity"], "^[0-9a-f]{64}$")
        self.assertEqual(
            document["region"]["settings"], {"n": 256, "seed": 0, "substeps": 10, "inert": 0.5}
        )
        compatible = document["compatible_with"]
        self.assertEqual((compatible["box"], compatible["substeps"]), ([0, 7], SUBSTEPS))
        self.assertEqual(compatible["reducer_set_identity"], self.identity)
        self.assertEqual(compatible["held_fixed"]["GlobalBaryonFraction"], "0.17")
        self.assertEqual(compatible["run_inputs"], run_time_inputs(self.spec))
        masked = document["region"]["masked_columns"]
        self.assertEqual(masked["declared"], 1)

    def test_a_rerun_replaces_the_file(self):
        result = self.rescore(self.f2_path, "--seed", "1")
        self.assertEqual(result["path"], self.f2["path"])
        self.assertEqual(result["document"]["region"]["settings"]["seed"], 1)
        self.assertEqual(result["document"]["best"]["key"], self.candidates["C"])

    def test_known_bad_a_run_count_change_writes_nothing_and_exits_2(self):
        before = self.f1["path"].read_bytes()
        real = rescore_module.stored_run_keys
        calls = []

        def growing(store):
            calls.append(store)
            keys = real(store)
            return keys if len(calls) == 1 else [*keys, "e" * 64]

        with mock.patch.object(rescore_module, "stored_run_keys", growing):
            status, _, err = self.main(
                "rescore",
                "--spec",
                str(self.spec_path),
                "--fit",
                str(self.f1_path),
                "--emulator",
                self.emulator,
                "--n",
                "256",
            )
        self.assertEqual(status, 2, err)
        self.assertIn(f"{self.stored_runs()} runs", err)
        self.assertIn(f"{self.stored_runs() + 1} when", err)
        self.assertEqual(self.f1["path"].read_bytes(), before)

    def test_known_bad_a_stale_emulator_is_refused(self):
        """R9: rescore recomputes its region through region.region after
        region.emulator_training, so an emulator whose training sets now give another training
        identity than its recorded one (a changed run, reduction, column transform or training
        code, simulated) is refused (exit 1), naming both, and nothing is written. The known-good
        is every other rescore here."""
        before = self.f2["path"].read_bytes()
        real = region_module.training_data

        def stale(*args, **kwargs):
            """The real training data (so its rows are the recorded ones) under another identity."""
            return dataclasses.replace(real(*args, **kwargs), identity="2" * 64)

        with mock.patch.object(region_module, "training_data", side_effect=stale):
            status, _, err = self.main(
                "rescore",
                "--spec",
                str(self.spec_path),
                "--fit",
                str(self.f2_path),
                "--emulator",
                self.emulator,
                "--n",
                "256",
            )
        self.assertEqual(status, 1, err)
        self.assertIn("2" * 64, err)
        self.assertEqual(self.f2["path"].read_bytes(), before)
        self.assertEqual(self.runs_logged(), self.logged)

    def test_known_bad_a_malformed_record_is_counted_and_the_scan_goes_on(self):
        """R13: candidate B's record with its attempts in each shape no reader can read is
        counted among the incompatible runs under the store's malformed-record reason (the key
        written <key>), the scan goes on (C is still the best under F2, A, C and the training runs
        still candidates), and the record's bytes are unchanged; then B is restored."""
        key = self.candidates["B"]
        path = self.store / "runs" / key / "record.json"
        original = path.read_bytes()
        try:
            for shape in MALFORMED_ATTEMPTS:
                with self.subTest(shape=shape):
                    written = malform_record(self.store, key, shape)
                    result = self.rescore(self.f2_path)
                    document = result["document"]
                    reasons = {e["key"]: e["reason"] for e in document["incompatible"]["runs"]}
                    where = str(path).replace(key, "<key>")
                    self.assertTrue(
                        reasons[key].startswith(f"{MALFORMED_RECORD}: {where} ("), reasons[key]
                    )
                    self.assertEqual(document["incompatible"]["by_reason"][reasons[key]], 1)
                    self.assertEqual(document["best"]["key"], self.candidates["C"])
                    candidates = {c["key"] for c in document["candidates"]["runs"]}
                    self.assertNotIn(key, candidates)
                    self.assertIn(self.candidates["A"], candidates)
                    self.assertEqual(path.read_bytes(), written)
        finally:
            path.write_bytes(original)
        self.assertEqual(self.runs_logged(), self.logged)

    def test_an_empty_region_is_rescored(self):
        """R14: under F2 with an implausibility cut of 1e-9 the recomputed region is empty (no
        sample point's I is below it): the rescore still exits 0, records the empty region with
        its best attainable point, and scores every compatible run (the score does not depend on
        the cut), C still the best."""
        raw = fit_of(CENTRES[1:], 2)
        raw["implausibility_cut"] = 1e-9
        path = self.base / "f2-empty.yaml"
        path.write_text(yaml.safe_dump(raw, sort_keys=False))
        result = self.rescore(path)
        region = result["document"]["region"]
        self.assertTrue(region["empty"])
        self.assertEqual(region["volume"]["non_implausible"], 0)
        self.assertIsNotNone(region["best_attainable"])
        self.assertEqual(result["document"]["best"]["key"], self.candidates["C"])
        self.assertEqual(
            result["document"]["candidates"]["count"], self.f2["document"]["candidates"]["count"]
        )

    def test_known_bad_refused_inputs_exit_1(self):
        base = ["rescore", "--spec", str(self.spec_path), "--fit", str(self.f2_path)]
        for arguments, fragment in (
            (["--emulator", "0" * 64], "0" * 64),
            (["--emulator", self.emulator, "--substeps", "30"], "30"),
            (["--emulator", self.emulator, "--n", "100"], "100"),
        ):
            with self.subTest(arguments=arguments):
                status, _, err = self.main(*base, *arguments)
                self.assertEqual(status, 1, err)
                self.assertIn(fragment, err)
        missing = self.base / "no-store.yaml"
        raw = yaml.safe_load(self.spec_path.read_text())
        raw["store"] = str(self.base / "absent")
        missing.write_text(yaml.safe_dump(raw, sort_keys=False))
        status, _, err = self.main(
            "rescore",
            "--spec",
            str(missing),
            "--fit",
            str(self.f2_path),
            "--emulator",
            self.emulator,
        )
        self.assertEqual(status, 1, err)
        self.assertIn(str(self.base / "absent"), err)

    def test_the_incompatibility_check_and_the_shared_comparison_agree(self):
        """A stored candidate run: :func:`~mimic_bench.store.differing_key_fields` finds nothing
        differing in it, names the field a record's edit changed (the executable's hash only when
        asked to bind it), answers :data:`~mimic_bench.store.KEY_DIFFERS` when only its key is
        wrong, and ``incompatibility`` reports the same fields (``differs in ...``) or key."""
        key = self.candidates["A"]
        with StoreLock(self.store):
            design = stored_design(self.spec, self.store, "cand")
        row = design.rows[self.sets["cand"].index(key)]
        record = read_record(self.store, key)
        fields = record["key_fields"]
        template = parse_template(self.spec.template.read_bytes(), self.spec.template)
        arguments = (
            self.spec,
            template,
            row_parameters(self.spec, row),
            int(row.value("SubSteps")),
        )
        self.assertEqual(differing_key_fields(*arguments, key, fields), [])
        self.assertEqual(
            differing_key_fields(*arguments, key, fields, executable_sha256="0" * 64),
            ["executable_sha256"],
        )
        expected = rescore_module.expected_fields(
            self.spec, prepare_inputs(self.spec), SUBSTEPS, fields["executable_sha256"]
        )
        self.assertEqual(rescore_module.incompatibility(self.spec, expected, key, record)[0], None)
        edited = {
            **fields,
            "run_file_sha256": "f" * 64,
            "parameters": {**fields["parameters"], "x": "1"},
        }
        self.assertEqual(
            differing_key_fields(*arguments, key, edited), ["parameters", "run_file_sha256"]
        )
        # The run file's hash alone differs: rescoring reports the shared comparison's field.
        edited = {**fields, "run_file_sha256": "f" * 64}
        self.assertEqual(differing_key_fields(*arguments, key, edited), ["run_file_sha256"])
        refused, _ = rescore_module.incompatibility(
            self.spec, expected, key, {**record, "key_fields": edited}
        )
        self.assertEqual(refused.reason, OTHER_RUN_FILE)
        self.assertEqual(refused.detail, "differs in run_file_sha256")
        self.assertEqual(differing_key_fields(*arguments, "e" * 64, fields), [KEY_DIFFERS])
        refused, _ = rescore_module.incompatibility(self.spec, expected, "e" * 64, record)
        self.assertEqual(refused.reason, OTHER_KEY)
        self.assertIn(rescore_module.run_key(fields), refused.detail)

    def test_a_run_recorded_under_other_run_time_inputs_is_incompatible(self):
        """Candidate A's record carries the run-time inputs it ran under, the current ones: it is
        compatible. Recorded under another simulation_info.yaml it is incompatible, naming the
        role; with no run-time inputs recorded (a run stored before they were) it is compatible.
        A scan against other current inputs counts every recorded run under that reason."""
        key = self.candidates["A"]
        record = read_record(self.store, key)
        inputs = prepare_inputs(self.spec)
        origin = read_lineage(self.store).origin
        expected = rescore_module.expected_fields(self.spec, inputs, SUBSTEPS, origin)
        self.assertEqual(dict(expected.run_inputs), dict(inputs.run_inputs))
        attempt = record["attempts"][-1]
        self.assertEqual(attempt["run_inputs"], dict(inputs.run_inputs))
        self.assertIsNone(rescore_module.incompatibility(self.spec, expected, key, record)[0])
        other = {**attempt["run_inputs"], "simulation_info": "0" * 64}
        edited = {
            **record,
            "attempts": [*record["attempts"][:-1], {**attempt, "run_inputs": other}],
        }
        refused, _ = rescore_module.incompatibility(self.spec, expected, key, edited)
        self.assertEqual(refused.reason, OTHER_RUN_INPUTS)
        self.assertIn(f"simulation_info recorded {'0' * 12}, now ", refused.detail)
        unrecorded = {k: v for k, v in attempt.items() if k != "run_inputs"}
        bare = {**record, "attempts": [*record["attempts"][:-1], unrecorded]}
        self.assertIsNone(rescore_module.incompatibility(self.spec, expected, key, bare)[0])
        moved = dataclasses.replace(expected, run_inputs=other)
        fit = load_fit_definition(self.f2_path, self.spec)
        with StoreLock(self.store):
            scan = rescore_module.scan_runs(self.spec, self.store, fit, moved, self.identity)
        self.assertEqual(scan.candidates, ())
        self.assertIn(OTHER_RUN_INPUTS, scan.counts())

    def gated(self, min_runs: int):
        """F2 with a validation criterion; each ``min_runs`` is its own fit identity (and so its
        own records and ``rescore.json``)."""
        path = self.base / f"gated-{min_runs}.yaml"
        path.write_text(
            yaml.safe_dump(
                {**fit_of(CENTRES[1:], 2), "validation": {**CRITERION, "min_runs": min_runs}},
                sort_keys=False,
            )
        )
        fit = load_fit_definition(path, self.spec)
        return path, fit, self.store / "rescores" / fit.identity / "rescore.json"

    def rescore_gated(self, path, *arguments):
        return self.main(
            *("rescore", "--spec", str(self.spec_path), "--fit", str(path)),
            *("--emulator", self.emulator, "--n", "256", *arguments),
        )

    def test_a_fit_without_a_block_records_not_judged(self):
        self.assertEqual(self.f2["document"]["validation"], {"status": "not judged", "records": []})
        self.assertIn("not judged", self.f2["out"])

    def test_known_bad_a_block_without_a_passing_record_is_refused_and_writes_nothing(self):
        path, fit, written = self.gated(2)
        status, _, err = self.rescore_gated(path)
        self.assertEqual(status, 1, err)
        self.assertIn(self.emulator, err)
        self.assertIn(fit.identity, err)
        self.assertFalse(written.exists())
        self.assertEqual(self.runs_logged(), self.logged)

    def test_known_good_a_passing_record_runs_and_is_recorded(self):
        path, fit, written = self.gated(3)
        record = write_gate_record(self.store, self.emulator, fit, "pass")
        status, _, err = self.rescore_gated(path)
        self.assertEqual(status, 0, err)
        recorded = json.loads(written.read_text())["validation"]
        self.assertEqual(recorded["status"], "passed")
        [entry] = recorded["records"]
        self.assertEqual(
            (entry["file"], entry["sha256"]), ("b.json", sha256_bytes(record.read_bytes()))
        )

    def test_a_passing_record_under_another_fit_does_not_count(self):
        path, fit, _ = self.gated(4)
        other_path, other, written = self.gated(5)
        write_gate_record(self.store, self.emulator, fit, "pass")
        status, _, err = self.rescore_gated(other_path)
        self.assertEqual(status, 1, err)
        self.assertIn(other.identity, err)
        self.assertFalse(written.exists())

    def test_allowing_unvalidated_runs_a_refusal_and_records_the_override(self):
        path, _, written = self.gated(6)
        status, out, err = self.rescore_gated(path, "--allow-unvalidated")
        self.assertEqual(status, 0, err)
        self.assertIn("OVERRIDDEN", out)
        recorded = json.loads(written.read_text())["validation"]
        self.assertEqual(
            (recorded["status"], recorded["reason"], recorded["records"]),
            ("overridden", "no record", []),
        )


if __name__ == "__main__":
    unittest.main()
