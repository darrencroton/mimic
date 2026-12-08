"""The ``benchmark`` command (:mod:`mimic_bench.benchmark`) end to end.

The command runs on a fake Mimic root (:func:`common.fake_mimic_root`) carrying the test spec
``tests/specs/mini-store-test.yaml``, an emulator fitted to analytic functions
(:func:`common.save_fixture_emulator`) and a region directory written here with the fields
``region --posterior`` writes and the benchmark reads (:func:`write_region_directory`).
"""

import ast
import contextlib
import dataclasses
import io
import json
import math
import os
import re
import shutil
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np
import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.benchmark as benchmark_module  # noqa: E402
import mimic_bench.benchmark_base as base_module  # noqa: E402
import mimic_bench.cli as cli  # noqa: E402
import mimic_bench.design as design_module  # noqa: E402
import mimic_bench.polish as polish_module  # noqa: E402
import mimic_bench.region as region_module  # noqa: E402
import mimic_bench.scoring as scoring_module  # noqa: E402
import mimic_bench.search as search_module  # noqa: E402
import mimic_bench.searches as searches_module  # noqa: E402
import test_store  # noqa: E402
from common import (  # noqa: E402
    FAKE_MIMIC_MODE,
    FAKE_MIMIC_RUNS,
    assert_approx,
    class_tmp_path,
    fake_calibration_mimic_script,
    fake_mimic_root,
    in_process_mimic,
    rebuild_fake_mimic,
    require_mimic_executable,
    run_named_set,
    save_fixture_emulator,
    tmp_path,
    write_proposed_design,
)
from mimic_bench.adopt import adopt_command  # noqa: E402
from mimic_bench.benchmark import load_region_inputs  # noqa: E402
from mimic_bench.benchmark_base import (  # noqa: E402
    BENCHMARK_FORMAT_VERSION,
    CONSISTENT,
    OUTSIDE,
    SCORE_NOTE,
    BenchmarkError,
    default_size,
)
from mimic_bench.calibration_spec import load_calibration_spec  # noqa: E402
from mimic_bench.fit_definition import load_fit_definition  # noqa: E402
from mimic_bench.polish import TRR_STOP_REASONS  # noqa: E402
from mimic_bench.posterior import Draws, classify, sampled_parameters, summarise  # noqa: E402
from mimic_bench.provenance import sha256_bytes  # noqa: E402
from mimic_bench.reduction import reducer_set_identity  # noqa: E402
from mimic_bench.scoring import weighted_residuals  # noqa: E402
from mimic_bench.searches import (  # noqa: E402
    check_region_substeps,
    faces_of,
    planned_keys,
    polish_set_name,
    swarm_hash,
    swarm_set_name,
)
from mimic_bench.sensitivity import SensitivityError  # noqa: E402
from mimic_bench.statistics import load_mimic_helpers  # noqa: E402
from mimic_bench.store import read_record
from mimic_bench.store_designs import SET_NAME_PATTERN, stored_design
from mimic_bench.store_files import LOCK_NAME, StoreLock
from mimic_bench.store_inputs import Lineage, write_lineage
from mimic_bench.training import run_columns  # noqa: E402
from mimic_bench.validation import emulator_gate  # noqa: E402
from test_scoring import TABLE_LINEAR  # noqa: E402
from test_store import raw_mini_spec  # noqa: E402
from test_validation import CRITERION, write_gate_record  # noqa: E402

# The command, end to end.

SUBSTEPS = 14
"""The region's SubSteps value (the test spec's range is [10, 20])."""


BOX = (0.3, 0.7)
"""Every searched parameter's unit range in the fixture region."""


def mini_fit() -> dict:
    """A fit definition on the test spec: smf_z0 at two bins of Baldry et al.'s table."""
    return {
        "name": "mini fit",
        "statistics": [
            {
                "name": "smf_z0",
                "weight": 1,
                "sigma_disc": 0.1,
                "error_model": TABLE_LINEAR,
                "mask": {"centres": [9.55, 10.05]},
            }
        ],
        "implausibility_cut": 3,
    }


def write_region_directory(
    directory: Path,
    spec,
    fit,
    emulator: str,
    *,
    empty: bool = False,
    seed: int = 0,
    substeps: int = SUBSTEPS,
    changes: dict | None = None,
    free: int | None = None,
    chain: np.ndarray | None = None,
    thinning: int = 1,
    levels: tuple[float, ...] = (0.68, 0.9, 0.9974),
) -> Path:
    """A region directory with the fields ``region --posterior`` writes and the benchmark reads:
    ``region.json`` (the spec file's SHA-256 and current reducer-set identity, SubSteps
    ``substeps``, each parameter's unit range :data:`BOX`, or none when ``empty``; with ``free``,
    only the first ``free`` parameters' ranges are :data:`BOX` and every other one is the single
    value [0.5, 0.5], a width that only shapes this record, since a search covers the whole unit
    cube; ``changes`` replaces top-level fields), ``posterior-draws.npz`` (``chain`` stored every
    ``thinning``-th step; by default a chain of 50 steps x 8 walkers uniform in the box, then the
    inert coordinate's column uniform on [0, 1], drawn after the searched columns so those are the
    same as without it) and ``posterior.json`` (format 2, recording the region's identities and
    SHA-256, the draws' SHA-256, the searched parameters, the inert coordinate's name and column and
    the summary of the whole ``chain`` at ``levels``)."""
    names = [parameter.name for parameter in spec.parameters.searched]
    identity = reducer_set_identity(spec, load_mimic_helpers(spec.repo_root))
    ranges = None
    if not empty:
        ranges = [
            {
                "name": name,
                "scale": "linear",
                "unit": list(BOX) if free is None or index < free else [0.5, 0.5],
            }
            for index, name in enumerate(names)
        ]
    region = {
        "format_version": 1,
        "fit_definition": {"identity": fit.identity},
        "emulator": emulator,
        "searched": names,
        "settings": {"n": 256, "seed": seed, "substeps": substeps, "inert": 0.5},
        "spec": {"source": str(spec.source), "sha256": sha256_bytes(spec.source.read_bytes())},
        "reducer_set_identity": identity,
        "training": {"identity": "1" * 64, "sets": ["fixture"]},
        "volume": {
            "fraction": 0.0 if empty else 0.1,
            "interval": [0.0, 0.2],
            "non_implausible": 0 if empty else 26,
            "sample": 256,
        },
        "ranges": ranges,
        **(changes or {}),
    }
    directory.mkdir(parents=True, exist_ok=True)
    region_bytes = (json.dumps(region, indent=2) + "\n").encode()
    (directory / "region.json").write_bytes(region_bytes)
    if chain is None:
        low, high = (0.0, 1.0) if empty else BOX
        rng = np.random.default_rng(seed)
        searched = rng.uniform(low, high, size=(50, 8, len(names)))
        chain = np.concatenate([searched, rng.uniform(0.0, 1.0, size=(50, 8, 1))], axis=2)
    buffer = io.BytesIO()
    np.savez(buffer, chain=chain[::thinning])
    (directory / "posterior-draws.npz").write_bytes(buffer.getvalue())
    levels = list(levels)
    summary = summarise(Draws(chain, sampled_parameters(spec), None, inert=True), levels)
    posterior = {
        "format_version": 2,
        "spec": region["spec"],
        "reducer_set_identity": region["reducer_set_identity"],
        "fit_definition": region["fit_definition"],
        "searched": names,
        "inert": {"name": spec.inert_control.name, "column": len(names)},
        "region": {"file": str(directory / "region.json"), "sha256": sha256_bytes(region_bytes)},
        "npz": {"file": "posterior-draws.npz", "sha256": sha256_bytes(buffer.getvalue())},
        "levels": levels,
        "settings": {"walkers": 8},
        "convergence": {"converged": True, "draws_short": False, "shortfall": []},
        "summary": summary.as_json(),
    }
    (directory / "posterior.json").write_text(json.dumps(posterior, indent=2) + "\n")
    return directory


def hold_all_but_first(ranges_path: Path, count: int) -> None:
    """Rewrite a ``parameter_ranges.yaml`` so only its first ``count`` searched parameters stay
    searched; the others are held at the run file's value."""
    seen = []

    def keep(match):
        seen.append(match)
        return match.group(0) if len(seen) <= count else "searched: false"

    ranges_path.write_text(re.sub(r"searched: true", keep, ranges_path.read_text()))


class BenchmarkCase(unittest.TestCase):
    """A fake Mimic root with the test spec, a fixture emulator, a fit and a region directory.

    The fake ``./mimic`` runs in-process (:func:`common.in_process_mimic`): these classes launch it
    hundreds of times.

    The fixture emulator records training set ``fixture`` with training identity
    :data:`FIXTURE_TRAINING` and is fitted to analytic functions, so no stored run gives it
    training data: the training identity its sets give now under the current code (what
    :func:`mimic_bench.region.emulator_training` reads) is simulated, as
    ``self.current_training`` (the recorded one unless a test changes it, to simulate a stale
    emulator)."""

    FIXTURE_TRAINING = "1" * 64
    """The training identity :func:`common.save_fixture_emulator` records."""

    SEARCHED = 2
    """The parameters the fixture root's ``parameter_ranges.yaml`` searches: the first two. The
    shipped file searches thirteen, and a polish over thirteen dimensions makes every benchmark
    several times slower for no gain here (``test_polish`` and :class:`TestBenchmarkWithMimic`
    cover the full dimension)."""

    FREE = SEARCHED
    """The fixture region's free parameters (:func:`write_region_directory`'s ``free``): all of
    the searched ones."""

    @staticmethod
    def cube(region):
        """The unit cube over the region's searched parameters: every search's box."""
        return ((0.0, 1.0),) * len(region.names)

    QUICK = (
        "--size",
        "3",
        "--generations",
        "2",
        "--workers",
        "3",
        "--starts",
        "1",
        "--polish-max-iterations",
        "1",
    )
    """Three searches of 3 particles and 2 batches, each polishing one start for one iteration."""

    SMALL = (
        "--size",
        "2",
        "--generations",
        "1",
        "--workers",
        "3",
        "--starts",
        "1",
        "--polish-max-iterations",
        "1",
    )
    """Three searches of 2 particles and 1 batch, each polishing one start for one iteration."""

    POLISHED = (
        "--size",
        "5",
        "--generations",
        "1",
        "--workers",
        "4",
        "--starts",
        "2",
        "--start-separation",
        "0.25",
        "--polish-max-iterations",
        "2",
    )
    """Three searches of 5 particles and 1 batch, each polishing two starts (at least a quarter of a
    gate unit apart) for at most two iterations."""

    BOX = None
    """The spec's box ``(first, last)``, or None for the test spec's own (files 0-7)."""

    def setUp(self):
        self.enterContext(in_process_mimic())
        self.base = tmp_path(self)
        raw = raw_mini_spec()
        raw["store"] = str(self.base / "store")
        if self.BOX is not None:
            raw["box"] = {"first_file": self.BOX[0], "last_file": self.BOX[1]}
        self.spec_path = self.base / "spec.yaml"
        self.spec_path.write_text(yaml.safe_dump(raw, sort_keys=False))
        self.root = fake_mimic_root(
            self.base, fake_calibration_mimic_script(), calibration_spec=self.spec_path
        )
        hold_all_but_first(self.root / "models/sage16/parameter_ranges.yaml", self.SEARCHED)
        self.spec = load_calibration_spec(self.spec_path, self.root)
        self.store = self.spec.store
        self.fit_path = self.base / "fit.yaml"
        self.fit_path.write_text(yaml.safe_dump(mini_fit(), sort_keys=False))
        self.fit = load_fit_definition(self.fit_path, self.spec)
        label = [o.column.label for o in self.fit.observed("smf_z0")][0]
        self.emulator = save_fixture_emulator(
            self.spec, {("smf_z0", label): lambda v: v["u_SubSteps"]}, points=16
        )
        self.region = write_region_directory(
            self.store / "regions" / "fixture", self.spec, self.fit, self.emulator, free=self.FREE
        )
        self.identity = reducer_set_identity(self.spec, load_mimic_helpers(self.root))
        self.current_training = self.FIXTURE_TRAINING
        self.training_reads = []

        def training_now(spec, store, sets, options=None):
            self.training_reads.append(list(sets))
            return SimpleNamespace(identity=self.current_training, runs=())

        patcher = mock.patch.object(region_module, "training_data", side_effect=training_now)
        patcher.start()
        self.addCleanup(patcher.stop)

    def main(self, *arguments, region=None):
        argv = ["benchmark", "--spec", str(self.spec_path), "--fit", str(self.fit_path)]
        argv += ["--emulator", self.emulator, "--region", str(region or self.region), *arguments]
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cli, "REPO_ROOT", self.root):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                status = cli.main(argv)
        return status, out.getvalue(), err.getvalue()

    def runs_logged(self) -> int:
        path = self.root / FAKE_MIMIC_RUNS
        return len(path.read_text().splitlines()) if path.exists() else 0

    def designs(self) -> dict:
        directory = self.store / "designs"
        if not directory.is_dir():
            return {}
        return {path.name: path.read_bytes() for path in sorted(directory.iterdir())}

    def benchmark_files(self) -> list:
        return sorted((self.store / "benchmarks").glob("*/benchmark.json"))

    def set_names(self) -> set:
        return {name[:-4] for name in self.designs() if name.endswith(".csv")}


def canonical(point: dict) -> tuple:
    """A benchmark.json history point's place in its search's canonical order, worked from its
    fields: 0 for a swarm point or its start j, its batch, and its row (the last field of its
    row id)."""
    return (point["start"] or 0, point["batch"], int(point["row_id"].rsplit("-", 1)[1]))


class TestBenchmarkCommand(BenchmarkCase):
    def test_known_good_end_to_end_then_every_run_reused(self):
        """Three searches of 3 particles and 2 batches, each polishing one start for one
        iteration: 18 swarm evaluations in six proposed sets named sw-<g>-s<seed>-gNN and the
        polishes' in sets sw-<p>-s<seed>-k1-pNN, every evaluation a stored, verified run reduced
        under the spec's reducer set, every row inside the unit cube at its SubSteps;
        benchmark.json holds every identity, setting and seed and the best run. A second
        invocation runs nothing, stores no new set and rewrites the same bytes."""
        status, out, err = self.main(*self.QUICK)
        self.assertEqual(status, 0, err + out)
        [path] = self.benchmark_files()
        document = json.loads(path.read_text())
        identity = reducer_set_identity(self.spec, load_mimic_helpers(self.root))
        names = self.set_names()
        generation_sets = {name for name in names if re.search(r"-g\d\d$", name)}
        self.assertEqual(len(generation_sets), 6)
        polish_sets = names - generation_sets
        self.assertEqual(
            polish_sets,
            {name for swarm in document["swarms"] for name in swarm["polishes"][0]["sets"]},
        )
        for name in names:
            self.assertIsNotNone(SET_NAME_PATTERN.fullmatch(name), name)
            self.assertRegex(name, r"^sw-[0-9a-f]{12}-s[123]-(g0[12]|k1-p0[1-3])$")
            self.assertLessEqual(len(name), 34)
        history = [point for swarm in document["swarms"] for point in swarm["history"]]
        self.assertEqual(len([point for point in history if point["phase"] == "swarm"]), 18)
        for point in history:
            record = read_record(self.store, point["key"])
            self.assertEqual(record["status"], "verified")
            self.assertIn(identity, record["reductions"])
            self.assertIn([point["set"], point["row_id"]], record["rows"])
            self.assertEqual(point["substeps"], SUBSTEPS)
            for value in point["unit"].values():
                self.assertTrue(0.0 <= value <= 1.0, value)
            self.assertTrue(math.isfinite(point["score"]))
        searched = document["searched"]
        best = document["best"]
        self.assertEqual(list(best["on_face"]), searched)
        self.assertEqual(best["on_face"], faces_of(list(best["unit"].values()), searched))
        self.assertEqual(len([line for line in out.splitlines() if "on a face" in line]), 1)
        self.assertEqual(document["settings"]["search"]["domain"], "unit_cube")
        self.assertEqual(
            [swarm["bounds"] for swarm in document["swarms"]], [[[0.0, 1.0]] * self.SEARCHED] * 3
        )
        keys = {point["key"] for point in history}
        self.assertEqual(self.runs_logged(), len(keys))
        for name, data in self.designs().items():
            if name.endswith(".csv"):
                rows = data.decode().splitlines()
                column = rows[0].split(",").index("SubSteps")
                self.assertEqual({row.split(",")[column] for row in rows[1:]}, {str(SUBSTEPS)})
        best = document["best"]
        self.assertEqual(best["score"], min(point["score"] for point in history))
        self.assertIn(best["key"], keys)
        self.assertEqual(set(best["unit"]), {p.name for p in self.spec.parameters.searched})
        self.assertIn(best["label"], (CONSISTENT, OUTSIDE))
        self.assertEqual(best["consistency"]["label"], best["label"])
        self.assertEqual(best["score_breakdown"]["score"], best["score"])
        largest = best["score_breakdown"]["largest_abs_residual_column"]
        self.assertEqual(largest["abs_residual"], abs(largest["signed_residual"]))
        self.assertEqual(
            largest["abs_residual"],
            max(abs(c["residual"]) for c in best["score_breakdown"]["columns"]),
        )
        self.assertEqual(
            set(document["settings"]["run_keys_from"]),
            {"executable_sha256", "inputs_sha256", "reducer_set_identity", "scoring_code_sha256"},
        )
        self.assertEqual(
            [s["statistic"] for s in best["score_breakdown"]["statistics"]], ["smf_z0"]
        )
        self.assertEqual(document["fit_definition"]["identity"], self.fit.identity)
        self.assertEqual(document["emulator"], self.emulator)
        self.assertEqual(document["reducer_set_identity"], identity)
        region_bytes = (self.region / "region.json").read_bytes()
        self.assertEqual(document["region"]["sha256"], sha256_bytes(region_bytes))
        self.assertEqual(
            document["posterior"]["sha256"],
            sha256_bytes((self.region / "posterior.json").read_bytes()),
        )
        self.assertEqual(document["spec"]["sha256"], sha256_bytes(self.spec_path.read_bytes()))
        settings = document["settings"]
        self.assertEqual(
            (settings["seeds"], settings["size"], settings["generations"]), ([1, 2, 3], 3, 2)
        )
        self.assertEqual(
            {k: settings[k] for k in ("score_margin", "score_fraction")},
            {"score_margin": 2.0, "score_fraction": 0.05},
        )
        self.assertEqual(path.parent.name, f"{self.fit.identity}-{settings['settings_sha256_12']}")
        self.assertEqual([s["seed"] for s in document["swarms"]], [1, 2, 3])
        self.assertEqual(document["failed_runs"]["count"], 0)
        agreed, verdict = document["agreement"], document["verdict"]
        self.assertEqual(
            agreed["null"]["best_scores"],
            [
                min(p["score"] for p in swarm["history"] if p["generation"] == 1)
                for swarm in document["swarms"]
            ],
        )
        self.assertEqual(verdict["searches"], "agree" if agreed["agree"] else "disagree")
        self.assertEqual((verdict["vacuous"], verdict["best"]), (agreed["vacuous"], best["label"]))
        self.assertEqual(
            document["posterior"]["convergence"],
            {"converged": True, "draws_short": False, "shortfall": []},
        )
        expected = (
            f"benchmark verdict: searches {verdict['searches']}"
            + (f" in {', '.join(verdict['differ'])}" if verdict["differ"] else "")
            + (f"; vacuous: {verdict['vacuous_reason']}" if verdict["vacuous"] else "")
            + f"; best run: {best['label']}"
        )
        self.assertEqual([l for l in out.splitlines() if "benchmark verdict:" in l], [expected])
        self.assertIn("posterior: converged", out)
        self.assertIn(f"wrote {path}", out)
        self.assertFalse((self.store / ".lock").exists())

        before = (self.runs_logged(), self.designs(), path.read_bytes())
        status, out, err = self.main(*self.QUICK)
        self.assertEqual(status, 0, err + out)
        self.assertEqual((self.runs_logged(), self.designs(), path.read_bytes()), before)
        self.assertIn("reused 9, reduced from kept output 0, run 0", out)

    def test_known_good_format_3_end_to_end_then_every_run_reused(self):
        """Three searches of 5 particles and 1 batch, each polishing two starts for at most two
        iterations: benchmark.json is format 3. Its settings drop polish_iterations and record the
        search's settings (the polish start rule's version, k, separation, floors and metric
        version, :data:`mimic_bench.search.GATE_METRIC_VERSION`) and
        the polish's (method, version, constants and caps). Each search records its polish starts
        (each one of its own swarm points), its shortfall, each start's polish (sets -k<j>-p01 to
        -pNN, numbered without a gap, their inert seeds, its batches, runs, iteration records and
        stop record) and where its best came from; every history point carries generation (null
        for a polish point), start, batch and role, in canonical order (the swarm by generation and
        row, then each start by batch and row); the best and the agreement's best scores are each
        search's lowest, the earliest in that order on a tie. A rerun runs nothing, stores no new
        set and rewrites the same bytes."""
        status, out, err = self.main(*self.POLISHED)
        self.assertEqual(status, 0, err + out)
        [path] = self.benchmark_files()
        document = json.loads(path.read_text())
        self.assertEqual(document["format_version"], 3)
        settings = document["settings"]
        self.assertNotIn("polish_iterations", settings)
        self.assertEqual(settings["start_rule"], 2)
        self.assertEqual(
            settings["search"],
            {
                "domain": "unit_cube",
                "start_rule_version": 2,
                "starts": 2,
                "separation": 0.25,
                "width_floor": 0.05,
                "unit_floor": 0.05,
                "metric_version": 1,
            },
        )
        self.assertEqual(
            settings["polish"],
            {
                "method": "trr",
                "version": 1,
                "constants": {
                    "delta_start": 0.1,
                    "delta_min": 0.015,
                    "delta_max": 0.15,
                    "ladder": [0.25, 0.5, 1.0, 2.0],
                    "rung_floor": 0.01,
                    "fit_radius_factor": 2.0,
                    "fit_radius_cap": 0.3,
                    "min_fit_factor": 2,
                    "poise_threshold": 0.25,
                    "small_gain": 0.005,
                    "small_gain_iterations": 3,
                },
                "max_iterations": 2,
                "max_runs": 240,
            },
        )
        searched = [parameter.name for parameter in self.spec.parameters.searched]
        best_scores = []
        for swarm in document["swarms"]:
            seed = swarm["seed"]
            history = swarm["history"]
            self.assertEqual(
                [canonical(point) for point in history], sorted(canonical(p) for p in history)
            )
            swarm_points = [p for p in history if p["phase"] == "swarm"]
            self.assertEqual(len(swarm_points), 5)
            for point in swarm_points:
                self.assertEqual(
                    (point["start"], point["batch"], point["role"]),
                    (None, point["generation"], "generation"),
                )
            self.assertEqual(swarm["polish_shortfall"], 2 - len(swarm["polish_starts"]))
            self.assertEqual(len(swarm["polish_starts"]), len(swarm["polishes"]))
            for j, (chosen, record) in enumerate(
                zip(swarm["polish_starts"], swarm["polishes"], strict=True), start=1
            ):
                self.assertEqual((chosen["start"], record["start"]), (j, j))
                [point] = [p for p in swarm_points if p["key"] == chosen["key"]]
                self.assertEqual((point["set"], point["row_id"]), (chosen["set"], chosen["row_id"]))
                self.assertEqual(chosen["unit"], point["unit"])
                prefix = f"sw-{swarm['polish_sha256_12']}-s{seed}-k{j}-p"
                self.assertEqual(
                    record["sets"], [f"{prefix}{b:02d}" for b in range(1, record["batches"] + 1)]
                )
                self.assertEqual(len(record["inert_seeds"]), record["batches"])
                for name in record["sets"]:
                    self.assertIsNotNone(SET_NAME_PATTERN.fullmatch(name), name)
                self.assertIn(record["stop"]["reason"], TRR_STOP_REASONS)
                self.assertLessEqual(len(record["iterations"]), 2)
                self.assertEqual(
                    set(record["stop"]),
                    {
                        "reason",
                        "converged",
                        "delta",
                        "predicted_top",
                        "last_gains",
                        "poised",
                        "valued_fit",
                        "held",
                        "projected_gradient",
                    },
                )
                self.assertTrue(set(record["stop"]["held"]) <= set(searched))
                points = [p for p in history if p["start"] == j]
                self.assertEqual(record["evaluations"], len(points))
                self.assertEqual(
                    sorted({p["batch"] for p in points}), list(range(1, len(record["sets"]) + 1))
                )
                for point in points:
                    self.assertEqual(point["generation"], None)
                    self.assertEqual(point["phase"], "polish")
                    self.assertEqual(point["set"], record["sets"][point["batch"] - 1])
                    self.assertIn(point["role"], ("start", "repair", "ladder"))
                self.assertEqual((points[0]["key"], points[0]["role"]), (chosen["key"], "start"))
            lowest = min(point["score"] for point in history)
            first = next(point for point in history if point["score"] == lowest)
            self.assertEqual(swarm["best"], first)
            expected_from = "swarm" if first["phase"] == "swarm" else f"start {first['start']}"
            self.assertEqual(swarm["best_from"], expected_from)
            best_scores.append(lowest)
        self.assertEqual(document["agreement"]["best_scores"], best_scores)
        best = document["best"]
        self.assertEqual(best["score"], min(best_scores))
        winner = document["swarms"][best_scores.index(min(best_scores))]
        self.assertEqual(best["seed"], winner["seed"])
        self.assertEqual(
            {k: best[k] for k in ("generation", "phase", "start", "batch", "role", "key")},
            {
                k: winner["best"][k]
                for k in ("generation", "phase", "start", "batch", "role", "key")
            },
        )
        failed = [entry for swarm in document["swarms"] for entry in swarm["failed"]]
        self.assertEqual(document["failed_runs"]["runs"], failed)

        before = (self.runs_logged(), self.designs(), path.read_bytes())
        status, out, err = self.main(*self.POLISHED)
        self.assertEqual(status, 0, err + out)
        self.assertEqual((self.runs_logged(), self.designs(), path.read_bytes()), before)

    def test_other_settings_give_other_directories_sharing_what_they_can(self):
        """A benchmark at other polish caps writes another directory but stores no new set and
        runs nothing (<p> leaves the caps out: here both polishes stop at their one iteration);
        one at another start separation writes another directory and other polish sets (<p>
        covers the separation) but shares every generation set (<g> covers no polish setting)."""
        status, _, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err)
        first, runs = self.set_names(), self.runs_logged()
        [one] = self.benchmark_files()
        status, _, err = self.main(*self.SMALL, "--polish-max-runs", "5")
        self.assertEqual(status, 0, err)
        self.assertEqual((self.set_names(), self.runs_logged()), (first, runs))
        files = self.benchmark_files()
        self.assertEqual(len(files), 2)
        [capped] = [path for path in files if path != one]
        self.assertEqual(json.loads(capped.read_text())["settings"]["polish"]["max_runs"], 5)
        status, _, err = self.main(*self.SMALL, "--start-separation", "0.5")
        self.assertEqual(status, 0, err)
        self.assertEqual(len(self.benchmark_files()), 3)
        added = self.set_names() - first
        self.assertTrue(added)
        self.assertTrue(all(re.search(r"-k1-p\d\d$", name) for name in added), added)
        hashes = {name.split("-")[1] for name in added} | {name.split("-")[1] for name in first}
        self.assertEqual(len(hashes), 3)  # one <g>, two <p>

    def test_the_set_hashes_and_names_worked_out(self):
        """<g> and <p>: the first 12 hex digits of the SHA-256 of the canonical JSON written out
        here. <p> covers exactly <g>, the polish's method, version and constants, the start rule's
        version, separation and floors, the width threshold and the posterior's SHA-256: it takes
        no k, no cap and no metric version (a new metric version leaves it unchanged, while the
        settings hash covers k, the caps and the metric version). A polish set name at the largest
        seed, start 4 and batch 81 is 34 characters; a batch outside 01 to 99 is refused."""
        g = swarm_hash("f" * 64, "a" * 64, "b" * 64, 3, 2, [(0.0, 1.0)])
        text = (
            '{"fit_identity":"' + "f" * 64 + '","posterior_sha256":"' + "b" * 64 + '",'
            '"region_sha256":"' + "a" * 64 + '","settings":{"bounds":[[0.0,1.0]],'
            '"generations":2,"size":3,"start_rule":2}}'
        )
        self.assertEqual(g, sha256_bytes(text.encode())[:12])
        p = searches_module.polish_hash(g, "b" * 64, 0.8, 1.0)
        text = (
            '{"polish":{"constants":{"delta_max":0.15,"delta_min":0.015,"delta_start":0.1,'
            '"fit_radius_cap":0.3,"fit_radius_factor":2.0,"ladder":[0.25,0.5,1.0,2.0],'
            '"min_fit_factor":2,"poise_threshold":0.25,"rung_floor":0.01,"small_gain":0.005,'
            '"small_gain_iterations":3},"method":"trr","version":1},'
            '"posterior_sha256":"' + "b" * 64 + '","start_rule":{"separation":1.0,'
            '"unit_floor":0.05,"version":2,"width_floor":0.05},"swarm_sha256_12":"' + g + '",'
            '"width_threshold":0.8}'
        )
        self.assertEqual(p, sha256_bytes(text.encode())[:12])
        with mock.patch.object(searches_module, "GATE_METRIC_VERSION", 2):
            self.assertEqual(searches_module.polish_hash(g, "b" * 64, 0.8, 1.0), p)
            self.assertEqual(searches_module.search_settings(3, 1.0)["metric_version"], 2)
        self.assertNotEqual(p, searches_module.polish_hash(g, "b" * 64, 0.8, 0.5))
        self.assertNotEqual(p, searches_module.polish_hash(g, "b" * 64, 0.7, 1.0))
        name = polish_set_name(p, 9999999999, 4, 81)
        self.assertEqual(name, f"sw-{p}-s9999999999-k4-p81")
        self.assertEqual(len(name), 34)
        self.assertIsNotNone(SET_NAME_PATTERN.fullmatch(name))
        for batch in (0, 100):
            with self.assertRaisesRegex(BenchmarkError, f"polish batch {batch}"):
                polish_set_name(p, 1, 1, batch)
        hashes = {
            benchmark_module.settings_hash(
                "a" * 64,
                "b" * 64,
                "e" * 64,
                (1, 2, 3),
                3,
                2,
                {"score_margin": 2.0},
                {"executable_sha256": "c" * 64},
                searches_module.search_settings(starts, 1.0),
                searches_module.polish_settings(40, runs),
            )
            for starts, runs in ((3, 240), (4, 240), (3, 239))
        }
        with mock.patch.object(searches_module, "GATE_METRIC_VERSION", 2):
            hashes.add(
                benchmark_module.settings_hash(
                    "a" * 64,
                    "b" * 64,
                    "e" * 64,
                    (1, 2, 3),
                    3,
                    2,
                    {"score_margin": 2.0},
                    {"executable_sha256": "c" * 64},
                    searches_module.search_settings(3, 1.0),
                    searches_module.polish_settings(40, 240),
                )
            )
        self.assertEqual(len(hashes), 4)

    def test_a_rerun_on_a_full_store_leaves_benchmark_json_unchanged(self):
        """The same benchmark again: the bytes and modification time are as they were and the last
        line is ``unchanged (already written)`` and the path."""
        self.assertEqual(self.main(*self.SMALL)[0], 0)
        [path] = self.benchmark_files()
        before = (path.read_bytes(), path.stat().st_mtime_ns)
        status, out, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err + out)
        self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), before)
        self.assertEqual(out.splitlines()[-1], f"unchanged (already written) {path}")

    def test_known_bad_a_rerun_never_replaces_a_benchmark_of_other_content(self):
        """The stored file changed by one byte: the rerun raises ``BenchmarkStopped`` (exit 2
        through ``cli.main``) naming the file, and the file is as the test left it."""
        self.assertEqual(self.main(*self.SMALL)[0], 0)
        [path] = self.benchmark_files()
        altered = path.read_bytes().replace(b'"format_version": 3', b'"format_version": 4', 1)
        path.write_bytes(altered)
        status, out, err = self.main(*self.SMALL)
        self.assertEqual(status, 2, out)
        self.assertIn(str(path), err)
        self.assertIn("format_version", err)
        self.assertEqual(path.read_bytes(), altered)

    def test_two_benchmarks_with_other_settings_store_disjoint_sets(self):
        """The same seeds with another size store other sets (the swarm hash covers the
        settings); both run. The hash of a known document is worked out here too."""
        status, _, err = self.main(*self.SMALL, "--seeds", "1,2,3")
        self.assertEqual(status, 0, err)
        first = self.set_names()
        status, _, err = self.main(*self.SMALL, "--size", "3", "--seeds", "1,2,3")
        self.assertEqual(status, 0, err)
        second = self.set_names() - first

        def generations(names):
            return {name for name in names if re.search(r"-g\d\d$", name)}

        self.assertEqual((len(generations(first)), len(generations(second))), (3, 3))
        self.assertEqual(len(self.benchmark_files()), 2)
        for name in first | second:
            self.assertIsNotNone(SET_NAME_PATTERN.fullmatch(name), name)
        # The swarm hash: SHA-256 of the canonical JSON, first 12 hex digits.
        h = swarm_hash("f" * 64, "a" * 64, "b" * 64, 3, 2, [(0.0, 1.0)])
        text = (
            '{"fit_identity":"' + "f" * 64 + '","posterior_sha256":"' + "b" * 64 + '",'
            '"region_sha256":"' + "a" * 64 + '","settings":{"bounds":[[0.0,1.0]],'
            '"generations":2,"size":3,"start_rule":2}}'
        )
        self.assertEqual(h, sha256_bytes(text.encode())[:12])
        self.assertEqual(swarm_set_name(h, 9999999999, 12), f"sw-{h}-s9999999999-g12")
        self.assertEqual(len(swarm_set_name(h, 9999999999, 12)), 31)

    def test_known_bad_failed_runs_are_listed_scored_inf_and_exit_2(self):
        """Every run fails (the fake Mimic exits 1): each scores +inf and is listed with its key
        and reason, the swarm goes on to its second batch, no swarm point is a polish start (none
        has a score: a shortfall of one per search, recorded), benchmark.json is written and the
        command exits 2."""
        (self.root / FAKE_MIMIC_MODE).write_text("exit1")
        status, out, err = self.main(*self.SMALL, "--generations", "2", "--seeds", "4,5,6")
        self.assertEqual(status, 2, err + out)
        [path] = self.benchmark_files()
        document = json.loads(path.read_text())
        self.assertEqual(len(self.set_names()), 6)
        failed = document["failed_runs"]
        history = [point for swarm in document["swarms"] for point in swarm["history"]]
        self.assertEqual(len(history), 12)
        self.assertEqual(failed["count"], 12)
        for point in history:
            self.assertIsNone(point["score"])
            self.assertIn("exit status 1", point["reason"])
        self.assertIn("failed: run", out)
        for swarm in document["swarms"]:
            self.assertEqual(
                (swarm["polish_starts"], swarm["polish_shortfall"], swarm["polishes"]), ([], 1, [])
            )
            self.assertEqual(swarm["best_from"], "swarm")
        self.assertIsNone(document["best"]["score_breakdown"])
        self.assertFalse(document["agreement"]["scores_agree"])
        verdict = document["verdict"]
        self.assertEqual(verdict["searches"], "disagree")
        self.assertIn("scores", verdict["differ"])
        self.assertIsNone(verdict["best"])
        self.assertFalse(verdict["vacuous"])
        self.assertIn(
            "no run has a score", [l for l in out.splitlines() if "benchmark verdict:" in l][0]
        )

    def test_an_unconverged_posterior_is_recorded_not_refused_and_a_disagreement_exits_0(self):
        """A posterior short of its draws and of Alpha's and Gamma's convergence (Gamma's entry as
        an older posterior wrote it, without ``kinds``, recorded as null): the benchmark runs,
        records them and prints the not-converged line. With both thresholds zero the searches'
        scores differ, a verdict of disagreement, and the exit status is still 0."""

        def unconverged(document):
            document["convergence"] = {
                "converged": False,
                "draws_short": True,
                "shortfall": [
                    {"name": "Alpha", "reason": "ess", "kinds": ["ess"]},
                    {"name": "Gamma", "reason": "ess below its target"},
                ],
            }

        directory = self.rewrite_posterior("unconverged", unconverged)
        status, out, err = self.main(
            *self.SMALL, "--score-margin", "0", "--score-fraction", "0", region=directory
        )
        self.assertEqual(status, 0, err + out)
        [path] = self.benchmark_files()
        document = json.loads(path.read_text())
        self.assertEqual(
            document["posterior"]["convergence"],
            {
                "converged": False,
                "draws_short": True,
                "shortfall": [
                    {"name": "Alpha", "kinds": ["ess"]},
                    {"name": "Gamma", "kinds": None},
                ],
            },
        )
        line = [line for line in out.splitlines() if line.startswith("posterior:")]
        self.assertEqual(len(line), 1)
        self.assertIn("not converged", line[0])
        for text in ("Alpha", "Gamma", "too few draws"):
            self.assertIn(text, line[0])
        self.assertEqual(document["verdict"]["searches"], "disagree")
        self.assertEqual(document["agreement"]["agree"], False)
        null = document["agreement"]["null"]
        self.assertEqual((null["score_margin"], null["score_fraction"], null["allowed"]), (0, 0, 0))

    def test_known_bad_a_rerun_after_failures_reuses_them_and_reproduces_the_benchmark(self):
        """The fake Mimic fails only the second round's runs (the three searches'
        second generation, its fault set for that one round); the searches go on, polishing their
        first generation's points. With the fault cleared, a rerun runs nothing (an unverified key
        is reused as a failure, never re-run), stores no new set, rewrites the same bytes and exits
        2 again with the same failures listed, in canonical order."""
        real = searches_module.run_round
        calls = []

        def faulty(spec, sets, **keywords):
            calls.append([entry.name for entry in sets])
            mode = self.root / FAKE_MIMIC_MODE
            if len(calls) == 2:
                mode.write_text("exit1")
            try:
                return real(spec, sets, **keywords)
            finally:
                if mode.exists():
                    mode.unlink()

        with mock.patch.object(searches_module, "run_round", faulty):
            status, out, err = self.main(*self.QUICK)
        self.assertEqual(status, 2, err + out)
        [path] = self.benchmark_files()
        document = json.loads(path.read_text())
        failed = document["failed_runs"]["runs"]
        self.assertEqual(len(failed), 9)
        self.assertEqual({entry["set"] for entry in failed}, set(calls[1]))
        self.assertEqual(
            [entry["set"] for entry in failed], sorted(entry["set"] for entry in failed)
        )
        for entry in failed:
            self.assertTrue(entry["reason"].startswith("unverified: exit status 1"), entry)
        before = (self.runs_logged(), self.designs(), path.read_bytes())
        status, out, err = self.main(*self.QUICK)
        self.assertEqual(status, 2, err + out)
        self.assertEqual((self.runs_logged(), self.designs(), path.read_bytes()), before)

    def test_known_bad_a_differing_stored_generation_set_stops_with_exit_2(self):
        """A set already stored under seed 1's second generation name with other points (as if
        the searches' inputs had changed since): the first round (every search's first
        generation) is stored and run, then the second round is refused whole, nothing of it
        stored (seed 2's and 3's second generations neither), and the benchmark stops, exit 2,
        naming the seed, the generation and why; no benchmark.json."""
        with StoreLock(self.store):
            region, posterior = load_region_inputs(
                self.region, self.spec, self.fit, self.emulator, self.identity
            )
        h = swarm_hash(self.fit.identity, region.sha256, posterior.sha256, 3, 2, self.cube(region))
        name = swarm_set_name(h, 1, 2)
        dimension = len(self.spec.parameters.searched) + 1
        write_proposed_design(self.spec, name, [[0.5] * dimension] * 3, 0)
        status, out, err = self.main(*self.QUICK)
        self.assertEqual(status, 2, err + out)
        for named in ("seed 1", "generation 2", name, "--seeds"):
            self.assertIn(named, err)
        self.assertEqual(
            self.set_names(), {swarm_set_name(h, seed, 1) for seed in (1, 2, 3)} | {name}
        )
        self.assertEqual(self.benchmark_files(), [])

    def test_known_bad_a_lock_taken_between_steps_exits_2_and_before_any_set_exits_1(self):
        """Another command's lock taken after the first round is run: the benchmark stops when it
        next takes the lock (to read the round's runs), exit 2, naming the round and its first set
        (seed 1, generation 1). The same lock held before the benchmark starts is a refusal before
        any set is stored: exit 1, nothing stored."""
        lock = self.store / ".lock"
        real = searches_module.run_round

        def then_locked(spec, sets, **keywords):
            result = real(spec, sets, **keywords)
            lock.write_text("host: other\n")
            return result

        with mock.patch.object(searches_module, "run_round", then_locked):
            status, out, err = self.main(*self.QUICK)
        self.assertEqual(status, 2, err + out)
        for named in ("seed 1", "generation 1", "StoreLockedError"):
            self.assertIn(named, err)
        self.assertEqual(self.benchmark_files(), [])
        self.assertEqual(len(self.set_names()), 3)
        lock.unlink()
        for path in (self.store / "designs").iterdir():
            path.unlink()
        lock.write_text("host: other\n")
        status, _, err = self.main(*self.QUICK)
        self.assertEqual(status, 1, err)
        self.assertIn(LOCK_NAME, err)
        self.assertEqual(self.designs(), {})
        lock.unlink()

    def test_known_bad_a_differing_stored_polish_set_stops_with_exit_2(self):
        """A set already stored under seed 1's start 1's second polish batch name (-k1-p02,
        iteration 1's first batch) with other points: every search's generation and its polish's
        start re-read (-k1-p01) are stored and run, then the third round is refused whole (no
        search's -k1-p02 stored) and the benchmark stops, exit 2, naming the seed, the start, the
        polish batch and why; no benchmark.json."""
        with StoreLock(self.store):
            region, posterior = load_region_inputs(
                self.region, self.spec, self.fit, self.emulator, self.identity
            )
        g = swarm_hash(self.fit.identity, region.sha256, posterior.sha256, 2, 1, self.cube(region))
        h = searches_module.polish_hash(g, posterior.sha256, 0.7, 1.0)
        name = polish_set_name(h, 1, 1, 2)
        dimension = len(self.spec.parameters.searched) + 1
        write_proposed_design(self.spec, name, [[0.5] * dimension] * 3, 0)
        status, out, err = self.main(*self.SMALL)
        self.assertEqual(status, 2, err + out)
        for named in ("seed 1", "start 1", "polish batch 02", name, "--seeds"):
            self.assertIn(named, err)
        self.assertEqual(self.benchmark_files(), [])
        stored = sorted(n.split("-", 2)[2] for n in self.set_names() if n != name)
        self.assertEqual(stored, sorted(f"s{s}-{b}" for s in (1, 2, 3) for b in ("g01", "k1-p01")))

    def test_known_bad_a_lock_taken_during_the_polish_exits_2_naming_its_batch(self):
        """Another command's lock taken after the round of the polishes' start re-reads (-k1-p01)
        is run: the benchmark stops, exit 2, naming the round and its first set (seed 1's start 1,
        polish batch 01); no benchmark.json, and the sets stored so far (g01 and -k1-p01 of every
        search) remain."""
        lock = self.store / ".lock"
        real = searches_module.run_round

        def then_locked(spec, sets, **keywords):
            result = real(spec, sets, **keywords)
            if sets[0].name.endswith("-p01"):
                lock.write_text("host: other\n")
            return result

        with mock.patch.object(searches_module, "run_round", then_locked):
            status, out, err = self.main(*self.SMALL)
        self.assertEqual(status, 2, err + out)
        for named in ("seed 1", "start 1", "polish batch 01", "StoreLockedError"):
            self.assertIn(named, err)
        self.assertEqual(self.benchmark_files(), [])
        stored = sorted(name.split("-", 2)[2] for name in self.set_names())
        self.assertEqual(stored, sorted(f"s{s}-{b}" for s in (1, 2, 3) for b in ("g01", "k1-p01")))
        lock.unlink()

    def test_known_bad_a_fatal_run_command_error_without_failed_keys_exits_2(self):
        """The round reports a fatal error (an input changed, say) with every key verified, in
        every set's errors: the benchmark stops, exit 2, naming the round's first set, with the
        round's message."""
        real = searches_module.run_round

        def fatal(spec, sets, **keywords):
            result = real(spec, sets, **keywords)
            changed = {
                name: dataclasses.replace(ran, status=2, errors=("simulated input change",))
                for name, ran in result.sets.items()
            }
            return dataclasses.replace(result, sets=changed, errors=("simulated input change",))

        with mock.patch.object(searches_module, "run_round", fatal):
            status, out, err = self.main(*self.QUICK)
        self.assertEqual(status, 2, err + out)
        for named in ("seed 1", "generation 1", "simulated input change"):
            self.assertIn(named, err)
        self.assertEqual(self.benchmark_files(), [])

    def test_an_adopted_rebuild_keeps_the_keys_and_another_is_refused(self):
        """The settings hash covers the store's canonical executable: a rebuilt ./mimic outside
        the store's lineage is refused (exit 2, naming ``adopt``) before any run; once adopted,
        ``planned_keys`` equal their values before, the benchmark reruns nothing and its
        benchmark.json is unchanged."""
        status, _, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err)
        [first] = self.benchmark_files()
        first_bytes = first.read_bytes()
        with StoreLock(self.store):
            before = planned_keys(self.spec)
        quiet = lambda _: None  # noqa: E731
        run_named_set(self.spec, "test", report=quiet, workers=2, timeout_s=60)  # the evidence
        runs = self.runs_logged()
        rebuilt = rebuild_fake_mimic(self.root)
        status, _, err = self.main(*self.SMALL)
        self.assertEqual(status, 2, err)
        self.assertIn(rebuilt[:12], err)
        self.assertIn("adopt", err)
        self.assertEqual(self.runs_logged(), runs)
        self.assertEqual(adopt_command(self.spec_path, self.root, workers=2, report=quiet), 0)
        with StoreLock(self.store):
            self.assertEqual(planned_keys(self.spec), before)
        runs = self.runs_logged()
        status, out, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err)
        self.assertEqual(self.benchmark_files(), [first])
        self.assertEqual(first.read_bytes(), first_bytes)
        self.assertEqual(self.runs_logged(), runs)

    def test_a_best_on_both_faces_records_and_prints_both(self):
        """A best whose first parameter is at unit 0 and second at unit 1 records ``lower`` and
        ``upper`` under ``best.on_face`` and prints both on the one face line."""
        real = benchmark_module.faces_of
        self.enterContext(
            mock.patch.object(
                benchmark_module, "faces_of", lambda unit, names: real([0.0, 1.0, *unit[2:]], names)
            )
        )
        status, out, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err + out)
        [path] = self.benchmark_files()
        on_face = json.loads(path.read_text())["best"]["on_face"]
        first, second = list(on_face)[:2]
        self.assertEqual((on_face[first], on_face[second]), ("lower", "upper"))
        self.assertIn(f"on a face of the search box: {first} (lower), {second} (upper)", out)

    def test_a_benchmark_from_before_the_domain_marker_is_never_rewritten(self):
        """The same inputs as a stored benchmark whose settings lack ``search.domain`` give
        another settings hash, so the rerun writes a new directory and leaves the old file's bytes
        as they were."""
        real = benchmark_module.search_settings
        with mock.patch.object(
            benchmark_module,
            "search_settings",
            lambda *args: {k: v for k, v in real(*args).items() if k != "domain"},
        ):
            status, out, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err + out)
        [old] = self.benchmark_files()
        old_bytes = old.read_bytes()
        self.assertNotIn("domain", json.loads(old_bytes)["settings"]["search"])
        status, out, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err + out)
        [new] = [path for path in self.benchmark_files() if path != old]
        self.assertNotEqual(new.parent.name, old.parent.name)
        self.assertEqual(old.read_bytes(), old_bytes)
        self.assertEqual(json.loads(new.read_text())["settings"]["search"]["domain"], "unit_cube")

    def test_an_empty_region_searches_the_whole_box(self):
        region = write_region_directory(
            self.store / "regions" / "empty", self.spec, self.fit, self.emulator, empty=True
        )
        status, _, err = self.main(*self.SMALL, region=region)
        self.assertEqual(status, 0, err)
        [path] = self.benchmark_files()
        document = json.loads(path.read_text())
        self.assertTrue(document["region"]["empty"])
        self.assertEqual(document["swarms"][0]["bounds"][0], [0.0, 1.0])

    def test_known_bad_refused_before_any_run(self):
        """A region directory without posterior.json or posterior-draws.npz, a region of another
        emulator, altered draws, two seeds, 100 generations, and each search setting out of range
        (--starts 0 or -1; a --start-separation of 0, -1, nan or inf; --polish-max-iterations 0
        or 50, above the 49 whose 1 + 2N = 99 batches keep two-digit -pNN names;
        --polish-max-runs 0) are refused (exit 1) before any set is stored or run; a --starts that
        is not an integer is a usage mistake (exit 2)."""
        cases = []
        for missing in ("posterior.json", "posterior-draws.npz"):
            directory = write_region_directory(
                self.base / f"no-{missing}", self.spec, self.fit, self.emulator
            )
            (directory / missing).unlink()
            cases.append(((), directory, missing))
        other = write_region_directory(self.base / "other", self.spec, self.fit, "e" * 64)
        cases.append(((), other, re.escape(str(other / "region.json")) + ".*emulator"))
        altered = write_region_directory(self.base / "altered", self.spec, self.fit, self.emulator)
        with (altered / "posterior-draws.npz").open("ab") as handle:
            handle.write(b"x")
        cases.append(((), altered, re.escape(str(altered / "posterior-draws.npz")) + ".*SHA-256"))
        other_spec = write_region_directory(
            self.base / "other-spec",
            self.spec,
            self.fit,
            self.emulator,
            changes={"spec": {"source": "x", "sha256": "0" * 64}},
        )
        cases.append(((), other_spec, re.escape(str(other_spec / "region.json")) + ".*spec.sha256"))
        other_reducer = write_region_directory(
            self.base / "other-reducer",
            self.spec,
            self.fit,
            self.emulator,
            changes={"reducer_set_identity": "f" * 64},
        )
        cases.append(
            ((), other_reducer, re.escape(str(other_reducer / "region.json")) + ".*reducer")
        )
        cases.append((("--seeds", "1,2"), self.region, "--seeds"))
        cases.append((("--generations", "100"), self.region, "generations.*100"))
        for flag, values in (
            ("--starts", ("0", "-1")),
            ("--start-separation", ("0", "-1", "nan", "inf")),
            ("--polish-max-iterations", ("0", "50")),
            ("--polish-max-runs", ("0",)),
        ):
            for value in values:
                cases.append(((flag, value), self.region, f"{flag}.*{value}"))
        for arguments, region, named in cases:
            with self.subTest(named=named):
                status, _, err = self.main(*arguments, region=region)
                self.assertEqual(status, 1, err)
                self.assertRegex(err, named)
        usage = io.StringIO()
        with contextlib.redirect_stderr(usage), self.assertRaises(SystemExit) as caught:
            cli.main(["benchmark", "--spec", str(self.spec_path), "--starts", "two"])
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("--starts", usage.getvalue())
        self.assertEqual(self.designs(), {})
        self.assertEqual(self.runs_logged(), 0)

    def rewrite_posterior(self, name: str, change=None, chain=None) -> Path:
        """A copy of the fixture's region directory whose ``posterior.json`` is changed by
        ``change`` (a function of its document) and, with ``chain``, whose draws are ``chain``
        (``posterior.json`` then records their SHA-256)."""
        directory = write_region_directory(self.base / name, self.spec, self.fit, self.emulator)
        document = json.loads((directory / "posterior.json").read_text())
        if chain is not None:
            buffer = io.BytesIO()
            np.savez(buffer, chain=chain)
            (directory / "posterior-draws.npz").write_bytes(buffer.getvalue())
            document["npz"]["sha256"] = sha256_bytes(buffer.getvalue())
        if change is not None:
            change(document)
        (directory / "posterior.json").write_text(json.dumps(document, indent=2) + "\n")
        return directory

    def test_known_bad_a_posterior_of_another_format_version_is_refused(self):
        """A posterior of format 1 (the inert coordinate conditioned, the chain of the searched
        parameters only), and a format-2 record stamped 1, 3, "2" or nothing: each refused
        (exit 1) by the version check, naming the file, the version found and the remedy, never
        by a later shape check, before any set is stored."""
        names = [parameter.name for parameter in self.spec.parameters.searched]
        stored = np.load(self.region / "posterior-draws.npz")["chain"]

        def format_1(document):
            document["format_version"] = 1
            del document["inert"]

        cases = [("format-1", format_1, stored[:, :, : len(names)], "1")]
        for value in (1, 3, "2", None):

            def stamp(document, value=value):
                if value is None:
                    del document["format_version"]
                else:
                    document["format_version"] = value

            cases.append((f"stamped-{value}", stamp, None, repr(value)))
        for name, change, chain, found in cases:
            with self.subTest(case=name):
                directory = self.rewrite_posterior(name, change, chain)
                status, _, err = self.main(*self.QUICK, region=directory)
                self.assertEqual(status, 1, err)
                self.assertIn(str(directory / "posterior.json"), err)
                self.assertIn(f"format version {found}", err)
                self.assertIn("--posterior", err)
        self.assertEqual(self.designs(), {})
        self.assertEqual(self.runs_logged(), 0)

    def test_the_classification_reads_the_searched_columns_only(self):
        """The inert column set equal to the first searched parameter's (r = 1 with it) and the
        stored summary rewritten from that chain: the classification the agreement rests on
        (:func:`posterior_classes`) is the searched parameters' alone, the first parameter has no
        inert partner, and every class equals the one the same draws without the inert column
        give (``|r|`` to 1e-12, the correlation of 13 columns against that of 14)."""
        names = [parameter.name for parameter in self.spec.parameters.searched]
        chain = np.load(self.region / "posterior-draws.npz")["chain"].copy()
        chain[:, :, -1] = chain[:, :, 0]
        directory = write_region_directory(
            self.base / "correlated", self.spec, self.fit, self.emulator, chain=chain
        )
        with StoreLock(self.store):
            _, posterior = load_region_inputs(
                directory, self.spec, self.fit, self.emulator, self.identity
            )
        self.assertGreater(posterior.summary.correlation[0, -1], 0.999)
        parameters = self.spec.parameters.searched
        summary, classes = base_module.posterior_classes(posterior, parameters, 0.7, 0.5)
        self.assertEqual(summary.names, tuple(names))
        self.assertEqual([c.name for c in classes], names)
        self.assertNotIn(self.spec.inert_control.name, classes[0].partners)
        alone = classify(
            summarise(Draws(chain[:, :, : len(names)], parameters, None), posterior.levels),
            0.7,
            0.5,
        )
        for ours, theirs in zip(classes, alone, strict=True):
            self.assertEqual(
                dataclasses.replace(ours, max_abs_r=0.0, abs_r=()),
                dataclasses.replace(theirs, max_abs_r=0.0, abs_r=()),
            )
            assert_approx(ours.max_abs_r, theirs.max_abs_r, rel_tol=1e-12)
            self.assertEqual([n for n, _ in ours.abs_r], [n for n, _ in theirs.abs_r])
            for (_, value), (_, other) in zip(ours.abs_r, theirs.abs_r, strict=True):
                assert_approx(value, other, rel_tol=1e-12)

    def test_known_bad_a_posterior_without_the_levels_the_benchmark_reads(self):
        """A posterior whose levels (and so its summary's intervals) lack 0.68 is refused, exit 1,
        naming its levels, before any set is stored or run."""
        directory = write_region_directory(
            self.base / "levels", self.spec, self.fit, self.emulator, levels=(0.5, 0.9)
        )
        status, _, err = self.main(*self.QUICK, region=directory)
        self.assertEqual(status, 1, err)
        self.assertIn(str(directory / "posterior.json"), err)
        self.assertIn("0.68", err)
        self.assertEqual(self.designs(), {})
        self.assertEqual(self.runs_logged(), 0)

    def test_known_good_widths_come_from_the_summary_not_the_thinned_draws(self):
        """A posterior whose draws are stored thinned (every 10th of 100 steps) while its summary
        is of the whole chain: the first parameter is narrow ([0.49, 0.51]) at every stored step
        and spans the box at the others, so its 90% width is about 0.36 over the chain and 0.02
        over the stored draws. With --width-threshold between the two, the benchmark classifies it
        as the summary says, not constrained, its width the summary's."""
        names = [parameter.name for parameter in self.spec.parameters.searched]
        rng = np.random.default_rng(7)
        chain = np.concatenate(
            [rng.uniform(*BOX, (100, 8, len(names))), rng.uniform(0.0, 1.0, (100, 8, 1))], axis=2
        )
        chain[::10, :, 0] = rng.uniform(0.49, 0.51, (10, 8))
        directory = write_region_directory(
            self.base / "thinned", self.spec, self.fit, self.emulator, chain=chain, thinning=10
        )
        document = json.loads((directory / "posterior.json").read_text())
        full = document["summary"]["parameters"][0]["intervals"][1]
        stored = np.quantile(chain[::10, :, 0], [0.05, 0.95])
        self.assertGreater(full["width_fraction_of_searched_range"], 0.3)
        self.assertLess(stored[1] - stored[0], 0.03)
        status, _, err = self.main(*self.QUICK, "--width-threshold", "0.2", region=directory)
        self.assertEqual(status, 0, err)
        [path] = self.benchmark_files()
        written = json.loads(path.read_text())
        self.assertNotIn(names[0], written["constrained"])
        first = written["classification"][0]
        self.assertEqual((first["name"], first["constrained"]), (names[0], False))
        self.assertEqual(first["width_90_fraction"], full["width_fraction_of_searched_range"])

    def test_known_bad_a_region_substeps_the_rows_cannot_carry_is_refused(self):
        """A spec holding SubSteps fixed at 12 cannot run a region judged at 14: refused, exit 1,
        before any set is stored."""
        raw = raw_mini_spec()
        raw["store"] = str(self.store)
        raw["substeps"] = {"fixed": 12}
        path = self.base / "fixed.yaml"
        path.write_text(yaml.safe_dump(raw, sort_keys=False))
        spec = load_calibration_spec(path, self.root)
        fit = load_fit_definition(self.fit_path, spec)
        region = write_region_directory(self.base / "fixed-region", spec, fit, self.emulator)
        argv = ["benchmark", "--spec", str(path), "--fit", str(self.fit_path)]
        argv += ["--emulator", self.emulator, "--region", str(region), *self.QUICK]
        err = io.StringIO()
        with mock.patch.object(cli, "REPO_ROOT", self.root):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                status = cli.main(argv)
        self.assertEqual(status, 1, err.getvalue())
        self.assertIn("SubSteps 14", err.getvalue())
        self.assertIn("12", err.getvalue())
        self.assertEqual(self.designs(), {})

    def test_known_bad_a_differing_first_generation_set_is_refused_with_its_reason(self):
        """A set already stored under seed 1's first generation name with other points: nothing
        is stored by the benchmark, so it is a refused input (exit 1), its message naming the seed,
        the generation and why."""
        with StoreLock(self.store):
            region, posterior = load_region_inputs(
                self.region, self.spec, self.fit, self.emulator, self.identity
            )
        h = swarm_hash(self.fit.identity, region.sha256, posterior.sha256, 3, 2, self.cube(region))
        dimension = len(self.spec.parameters.searched) + 1
        write_proposed_design(self.spec, swarm_set_name(h, 1, 1), [[0.5] * dimension] * 3, 0)
        status, out, err = self.main(*self.QUICK)
        self.assertEqual(status, 1, err + out)
        for named in ("seed 1", "generation 1", "--seeds"):
            self.assertIn(named, err)
        self.assertEqual(self.runs_logged(), 0)

    def test_known_bad_a_rebuild_between_generations_stops_with_exit_2(self):
        """./mimic rebuilt after the first round is run: the second round's binary is not in the
        store's lineage, so it is refused before any of its runs and the benchmark stops, exit 2,
        naming the round and its first set and ``adopt``."""
        real = searches_module.run_round
        executable = self.root / "mimic"

        def then_rebuilt(spec, sets, **keywords):
            result = real(spec, sets, **keywords)
            executable.write_text(executable.read_text() + "# rebuilt\n")
            return result

        with mock.patch.object(searches_module, "run_round", then_rebuilt):
            status, out, err = self.main(*self.QUICK)
        self.assertEqual(status, 2, err + out)
        for named in ("seed 1", "generation 2"):
            self.assertIn(named, err)
        self.assertIn("adopt", err)
        self.assertEqual(self.runs_logged(), 9)  # the first round's runs only
        self.assertEqual(self.benchmark_files(), [])

    def test_known_bad_a_switch_between_member_binaries_between_generations_stops_it(self):
        """The binary replaced after the first round by another member of the store's lineage:
        the keys are the same, but the rounds are held to the binary they started with, so the
        second round stops before any of its runs (exit 2, naming ``binary_sha256``)."""
        executable = self.root / "mimic"
        origin = sha256_bytes(executable.read_bytes())
        member = sha256_bytes((executable.read_text() + "# rebuilt\n").encode())
        write_lineage(
            self.store,
            Lineage(
                (
                    {"sha256": origin, "role": "origin", "utc": "t"},
                    {"sha256": member, "role": "adopted", "utc": "t"},
                )
            ),
        )
        real = searches_module.run_round

        def then_switched(spec, sets, **keywords):
            result = real(spec, sets, **keywords)
            rebuild_fake_mimic(self.root)
            return result

        with mock.patch.object(searches_module, "run_round", then_switched):
            status, out, err = self.main(*self.QUICK)
        self.assertEqual(status, 2, err + out)
        for named in ("seed 1", "generation 2"):
            self.assertIn(named, err)
        self.assertIn(f"binary_sha256 {origin} -> {member}", err)
        self.assertNotIn("--seeds", err)
        self.assertEqual(self.runs_logged(), 9)  # the first round's runs only
        self.assertEqual(self.benchmark_files(), [])

    def edit_simulation_info(self) -> None:
        info = self.root / "simulations" / self.spec.simulation / "simulation_info.yaml"
        info.write_text(info.read_text().replace("omega_matter: 0.25", "omega_matter: 0.26", 1))

    def assert_stopped_on_the_file(self, status: int, out: str, err: str) -> None:
        """Exit 2, the changed role named, and no advice to use new ``--seeds``."""
        self.assertEqual(status, 2, err + out)
        self.assertIn("simulation_info", err)
        self.assertNotIn("--seeds", err)
        self.assertEqual(self.benchmark_files(), [])

    def test_known_bad_a_run_time_input_edited_between_rounds_stops_the_second(self):
        """``simulation_info.yaml`` edited after the first round is run: the second round is
        refused before any of its runs, and the benchmark stops naming the role."""
        real = searches_module.run_round
        calls = []

        def then_edited(spec, sets, **keywords):
            calls.append(keywords.get("expected_run_inputs"))
            result = real(spec, sets, **keywords)
            if len(calls) == 1:
                self.edit_simulation_info()
            return result

        with mock.patch.object(searches_module, "run_round", then_edited):
            status, out, err = self.main(*self.QUICK)
        self.assert_stopped_on_the_file(status, out, err)
        for named in ("seed 1", "generation 2"):
            self.assertIn(named, err)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0], calls[1])
        self.assertEqual(self.runs_logged(), 9)  # the first round's runs only

    def test_known_bad_a_run_time_input_edited_after_the_emulator_check_runs_nothing(self):
        """The snapshot of the run-time inputs is taken before the emulator is accepted, so a file
        edited after that check and before the first round stops the benchmark with no run."""
        real = benchmark_module.check_emulator_current

        def then_edited(*arguments, **keywords):
            real(*arguments, **keywords)
            self.edit_simulation_info()

        with mock.patch.object(benchmark_module, "check_emulator_current", then_edited):
            status, out, err = self.main(*self.QUICK)
        self.assert_stopped_on_the_file(status, out, err)
        self.assertEqual(self.runs_logged(), 0)

    def test_known_bad_ctrl_c_outside_a_run_command_is_the_interruption(self):
        """Ctrl-C while a batch's design is built (outside a round's own handler): exit 2, the
        documented interruption, benchmark.json not written."""
        with mock.patch.object(searches_module, "proposed_design", side_effect=KeyboardInterrupt):
            status, _, err = self.main(*self.QUICK)
        self.assertEqual(status, 2, err)
        self.assertIn("interrupted", err)
        self.assertIn("benchmark.json", err)
        self.assertEqual(self.benchmark_files(), [])

    def test_known_bad_region_substeps_against_a_spec_without_substeps(self):
        """A spec without ``substeps`` runs at the template's held SubSteps: a region judged
        there is accepted, one judged at another value is refused."""
        raw = raw_mini_spec()
        del raw["substeps"]
        raw["store"] = str(self.store)
        path = self.base / "plain.yaml"
        path.write_text(yaml.safe_dump(raw, sort_keys=False))
        spec = load_calibration_spec(path, self.root)
        [held] = [int(h.value) for h in spec.held_fixed if h.key == "SubSteps"]
        check_region_substeps(spec, held, "region.json")
        with self.assertRaisesRegex(BenchmarkError, f"SubSteps {held + 1}.*{held}"):
            check_region_substeps(spec, held + 1, "region.json")

    def test_known_bad_a_region_without_posterior_files_is_refused_without_mimic(self):
        """The region's refusals come before the inputs are hashed: with no ./mimic at all, a
        region directory without posterior.json is still refused, exit 1."""
        (self.root / "mimic").unlink()
        (self.region / "posterior.json").unlink()
        status, _, err = self.main(*self.QUICK)
        self.assertEqual(status, 1, err)
        self.assertIn("posterior.json", err)

    def test_known_bad_a_stale_emulator_is_refused_before_any_run(self):
        """The region's emulator records training identity 1...1, but its training sets now
        give 2...2 under the current code (a changed run, reduction, column transform or training
        code, simulated): refused (exit 1) before any set is stored or run, naming the identity,
        both values and the remedy; the read is made holding the store lock. The known-good: the
        current identity, accepted and run."""
        locked = []
        real = region_module.training_data.side_effect

        def read(spec, store, sets, options=None):
            locked.append((Path(store) / LOCK_NAME).exists())
            return real(spec, store, sets, options=options)

        region_module.training_data.side_effect = read
        self.current_training = "2" * 64
        status, _, err = self.main(*self.QUICK)
        self.assertEqual(status, 1, err)
        for named in ("training identity", "2" * 64, self.FIXTURE_TRAINING, "emulate", "--seeds"):
            self.assertIn(named, err)
        self.assertEqual((self.designs(), self.runs_logged()), ({}, 0))
        self.assertEqual(self.benchmark_files(), [])
        self.current_training = self.FIXTURE_TRAINING
        status, _, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err)
        self.assertEqual(len(self.benchmark_files()), 1)
        self.assertEqual(locked, [True, True])

    def test_known_bad_an_emulator_of_another_reducer_set_is_stale_too(self):
        """The check is region.emulator_training's whole check: a SensitivityError (an
        emulator fitted under another reducer set, or with inputs that are not the spec's) becomes
        a BenchmarkError (exit 1), its message kept and worded as a mismatch with the spec, not as
        staleness."""
        with mock.patch.object(region_module, "check_emulator") as check_emulator:
            check_emulator.side_effect = SensitivityError("fitted under reducer set x")
            status, _, err = self.main(*self.QUICK)
        self.assertEqual(status, 1, err)
        self.assertIn("fitted under reducer set x", err)
        self.assertNotIn("training identity", err)
        self.assertEqual((self.designs(), self.runs_logged()), ({}, 0))

    def test_two_spellings_of_the_inputs_write_the_same_bytes(self):
        """The same spec, fit and region files named through a symlinked directory and a
        '..' component (and, on a case-insensitive filesystem, a case variant) write a
        byte-identical benchmark.json, each input recorded by one canonical spelling (the region's
        files relative to the store). The known-bad control: the spellings given differ."""
        status, _, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err)
        [path] = self.benchmark_files()
        first = path.read_bytes()
        document = json.loads(first)
        self.assertEqual(document["region"]["file"], "regions/fixture/region.json")
        self.assertEqual(document["posterior"]["file"], "regions/fixture/posterior.json")
        self.assertEqual(
            document["posterior"]["draws"]["file"], "regions/fixture/posterior-draws.npz"
        )
        canonical = benchmark_module.canonical_spelling
        self.assertEqual(document["spec"]["source"], canonical(self.spec_path, self.store))
        self.assertTrue(Path(document["spec"]["source"]).is_absolute())
        link = self.base.parent / f"{self.base.name}-link"
        link.symlink_to(self.base, target_is_directory=True)
        self.addCleanup(link.unlink)
        spellings = {
            "spec": link / "spec.yaml",
            "fit": self.base / "store" / ".." / "fit.yaml",
            "region": link / "store" / "regions" / "fixture",
        }
        if (self.base / "FIT.YAML").exists():  # a case-insensitive filesystem
            spellings["fit"] = self.base / "store" / ".." / "FIT.YAML"
        self.assertNotEqual(str(spellings["spec"]), str(self.spec_path))
        self.assertNotEqual(str(spellings["fit"]), str(self.fit_path))
        self.spec_path, self.fit_path = spellings["spec"], spellings["fit"]
        status, _, err = self.main(*self.SMALL, region=spellings["region"])
        self.assertEqual(status, 0, err)
        self.assertEqual(self.benchmark_files(), [path])
        self.assertEqual(path.read_bytes(), first)

    def test_canonical_spelling_settles_symlinks_case_and_the_store(self):
        """By unit: a file through a symlinked directory, '..' and (where the filesystem
        ignores case) a case variant gives one spelling; a file in the store is relative to it;
        another file gives another spelling."""
        canonical = benchmark_module.canonical_spelling
        link = self.base.parent / f"{self.base.name}-alias"
        link.symlink_to(self.base, target_is_directory=True)
        self.addCleanup(link.unlink)
        expected = canonical(self.fit_path, self.store)
        self.assertEqual(expected, (self.base.resolve() / "fit.yaml").as_posix())
        for spelled in (link / "fit.yaml", self.base / "store" / ".." / "fit.yaml"):
            self.assertEqual(canonical(spelled, self.store), expected)
        if (self.base / "FIT.YAML").exists():
            self.assertEqual(canonical(self.base / "FIT.YAML", self.store), expected)
            upper = self.base / "STORE" / "regions" / "fixture" / "REGION.JSON"
            self.assertEqual(canonical(upper, link / "store"), "regions/fixture/region.json")
        self.assertEqual(
            canonical(self.region / "region.json", link / "store"), "regions/fixture/region.json"
        )
        self.assertNotEqual(canonical(self.spec_path, self.store), expected)

    def test_edited_scoring_code_writes_a_new_benchmark_directory(self):
        """The settings hash covers the scoring code: other column-transform code hashes give a
        second directory, the first benchmark.json left as it was."""
        status, _, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err)
        [first] = self.benchmark_files()
        first_bytes = first.read_bytes()
        with mock.patch.object(
            scoring_module, "code_sha256", lambda spec, statistics: {"edited": "0" * 64}
        ):
            status, _, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err)
        self.assertEqual(len(self.benchmark_files()), 2)
        self.assertEqual(first.read_bytes(), first_bytes)

    def test_ctrl_c_after_the_file_is_written_says_so(self):
        """Ctrl-C while the report prints (benchmark.json already written): exit 2, the message
        says the file was written, and it is there."""
        with mock.patch.object(benchmark_module, "_report", side_effect=KeyboardInterrupt):
            status, _, err = self.main(*self.SMALL)
        self.assertEqual(status, 2, err)
        [path] = self.benchmark_files()
        self.assertIn("interrupted", err)
        self.assertIn(str(path), err)
        self.assertNotIn("not written", err)

    def test_default_size(self):
        self.assertEqual(len(self.spec.parameters.searched), 2)
        self.assertEqual(default_size(len(self.spec.parameters.searched)), 13)
        self.assertTrue(re.fullmatch(r"[0-9a-f]{64}", self.emulator))


class TestOneSidedBenchmark(BenchmarkCase):
    def test_benchmark_json_marks_a_limit_and_leaves_a_two_sided_fit_unmarked(self):
        """The fixture fit, then the same fit with smf_z0 ``upper`` (its own region directory):
        the two-sided benchmark.json has no ``sense`` and the plain score rule; the sensed one has
        ``sense`` on each of smf_z0's columns and the one-sided sentence in both rules."""
        status, out, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err + out)
        raw = mini_fit()
        raw["statistics"][0]["sense"] = "upper"
        self.fit_path = self.base / "upper.yaml"
        self.fit_path.write_text(yaml.safe_dump(raw, sort_keys=False))
        sensed = load_fit_definition(self.fit_path, self.spec)
        region = write_region_directory(
            self.store / "regions" / "upper", self.spec, sensed, self.emulator, free=self.FREE
        )
        status, out, err = self.main(*self.SMALL, region=region)
        self.assertEqual(status, 0, err + out)
        documents = {
            json.loads(path.read_text())["fit_definition"]["identity"]: json.loads(path.read_text())
            for path in self.benchmark_files()
        }
        two_sided, upper = documents[self.fit.identity], documents[sensed.identity]
        one_sided = f"{SCORE_NOTE}. {scoring_module.ONE_SIDED_NOTE}"
        for document, sense, rule in ((two_sided, None, SCORE_NOTE), (upper, "upper", one_sided)):
            breakdown = document["best"]["score_breakdown"]
            self.assertEqual({c.get("sense") for c in breakdown["columns"]}, {sense})
            self.assertEqual((document["score_rule"], breakdown["rule"]), (rule, rule))


class TestBenchmarkGate(BenchmarkCase):
    """A fit that declares a validation criterion: ``benchmark`` needs a passing record under it,
    read when the benchmark starts."""

    def gate_fit(self):
        """Switch to the fit with a criterion; its region is written by :meth:`write_region`."""
        self.fit_path.write_text(
            yaml.safe_dump({**mini_fit(), "validation": CRITERION}, sort_keys=False)
        )
        self.fit = load_fit_definition(self.fit_path, self.spec)
        self.write_region()

    def write_region(self, **changes):
        self.region = write_region_directory(
            self.store / "regions" / "gated",
            self.spec,
            self.fit,
            self.emulator,
            free=self.FREE,
            changes=changes,
        )

    def record(self, status):
        return write_gate_record(self.store, self.emulator, self.fit, status)

    def assert_nothing_written(self):
        self.assertEqual(self.benchmark_files(), [])
        self.assertEqual(self.designs(), {})
        self.assertEqual(self.runs_logged(), 0)

    def test_a_fit_without_a_block_records_not_judged(self):
        status, out, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err + out)
        [path] = self.benchmark_files()
        self.assertEqual(
            json.loads(path.read_text())["validation"], {"status": "not judged", "records": []}
        )
        self.assertIn("not judged", out)

    def test_known_bad_no_record_refuses_before_any_set_or_run(self):
        self.gate_fit()
        status, _, err = self.main(*self.SMALL)
        self.assertEqual(status, 1, err)
        self.assertIn(self.emulator, err)
        self.assertIn(self.fit.identity, err)
        self.assert_nothing_written()

    def test_known_good_a_passing_record_runs_and_is_recorded(self):
        self.gate_fit()
        record = self.record("pass")
        status, out, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err + out)
        [path] = self.benchmark_files()
        recorded = json.loads(path.read_text())["validation"]
        self.assertEqual(recorded["status"], "passed")
        [entry] = recorded["records"]
        self.assertEqual(
            (entry["file"], entry["sha256"]), ("b.json", sha256_bytes(record.read_bytes()))
        )

    def test_known_bad_a_record_replaced_by_a_failing_one_after_the_region_refuses(self):
        self.gate_fit()
        self.record("pass")
        passed = emulator_gate(self.store, self.emulator, self.fit, report=lambda _: None)
        self.assertEqual(passed["status"], "passed")
        self.write_region(validation=passed)  # the region and its posterior record the pass
        self.record("fail")  # the same set's record, replaced after the region was written
        status, _, err = self.main(*self.SMALL)
        self.assertEqual(status, 1, err)
        self.assertIn("b.json", err)
        self.assert_nothing_written()

    def test_allowing_unvalidated_runs_a_refusal_and_records_the_override(self):
        self.gate_fit()
        self.record("fail")
        status, out, err = self.main(*self.SMALL, "--allow-unvalidated")
        self.assertEqual(status, 0, err + out)
        self.assertIn("OVERRIDDEN", out)
        [path] = self.benchmark_files()
        recorded = json.loads(path.read_text())["validation"]
        self.assertEqual(
            (recorded["status"], recorded["reason"]), ("overridden", "a failed record")
        )


class TestSearchControls(BenchmarkCase):
    """The benchmark's searches through the store: determinism (C4), independence (C7), the
    schedule, reruns, the runs cap and k (C8), the rounds' composition and the set numbering.

    Each benchmark here is three searches of 4 particles and 1 batch on the fixture region's two
    free parameters (:data:`CONTROL`), polishing two starts at least a quarter of a gate unit apart
    (one gate unit is about 0.27 of the fixture's 0.4-wide box, so a full unit would often leave
    the second start unfound) for one iteration unless a test says otherwise. A fresh store
    (:meth:`fresh_store`) holds only the region and the emulator, at the same paths, so a benchmark
    run there is made from nothing with the same inputs."""

    CONTROL = (
        "--size",
        "4",
        "--generations",
        "1",
        "--workers",
        "4",
        "--starts",
        "2",
        "--start-separation",
        "0.25",
        "--polish-max-iterations",
        "1",
    )

    def fresh_store(self) -> None:
        """Move the store aside and start a new one at the same path holding only its region and
        emulator directories."""
        aside = self.base / f"store-aside-{len(list(self.base.glob('store-aside-*')))}"
        os.rename(self.store, aside)
        self.store.mkdir()
        for name in ("regions", "emulators"):
            shutil.copytree(aside / name, self.store / name)

    def written(self, *arguments) -> tuple[bytes, dict]:
        status, out, err = self.main(*self.CONTROL, *arguments)
        self.assertEqual(status, 0, err + out)
        [path] = [p for p in self.benchmark_files() if self.settings_of(p) == arguments]
        return path.read_bytes(), json.loads(path.read_text())

    def settings_of(self, path: Path) -> tuple:
        """Which of this class's benchmarks a file is: the arguments it was run with beyond
        :data:`CONTROL`, read back from its settings."""
        settings = json.loads(path.read_text())["settings"]
        arguments = []
        if settings["search"]["starts"] != 2:
            arguments += ["--starts", str(settings["search"]["starts"])]
        if settings["search"]["separation"] != 0.25:
            arguments += ["--start-separation", f"{settings['search']['separation']:g}"]
        if settings["polish"]["max_iterations"] != 1:
            arguments += ["--polish-max-iterations", str(settings["polish"]["max_iterations"])]
        if settings["polish"]["max_runs"] != 240:
            arguments += ["--polish-max-runs", str(settings["polish"]["max_runs"])]
        if settings["seeds"] != [1, 2, 3]:
            arguments += ["--seeds", ",".join(str(seed) for seed in settings["seeds"])]
        return tuple(arguments)

    def command(self, **settings) -> tuple[int, list[str]]:
        """``benchmark_command`` called directly with :data:`CONTROL`'s settings (and
        ``settings``), its printed lines returned."""
        lines: list[str] = []
        status = benchmark_module.benchmark_command(
            self.spec_path,
            self.root,
            self.fit_path,
            self.emulator,
            self.region,
            size=4,
            generations=1,
            workers=4,
            starts=2,
            start_separation=0.25,
            polish_max_iterations=1,
            report=lines.append,
            **settings,
        )
        return status, lines

    def rounds_of(self, call) -> tuple[object, list[list[str]]]:
        """``call()`` with every round's set names recorded, in order."""
        real = searches_module.run_round
        rounds: list[list[str]] = []

        def recording(spec, sets, **keywords):
            rounds.append([entry.name for entry in sets])
            return real(spec, sets, **keywords)

        with mock.patch.object(searches_module, "run_round", recording):
            return call(), rounds

    def test_c4_the_same_inputs_give_the_same_bytes(self):
        """C4. The benchmark from nothing twice (a fresh store between, the same inputs at the same
        paths) writes the same benchmark.json bytes, the second time at another worker count, and
        makes the same number of runs.

        Known-bad: an implementation whose output varies between runs of identical inputs (here a
        writer that also records when it wrote, as a wall-clock time would): run twice, each in a
        fresh store, with the same arguments, its two files fail the same byte comparison. A
        sensitivity check besides: other seeds write other bytes."""
        runs = self.runs_logged()
        first, _ = self.written()
        made = self.runs_logged() - runs
        self.assertGreater(made, 12)
        self.fresh_store()
        runs = self.runs_logged()
        status, out, err = self.main(*self.CONTROL, "--workers", "1")
        self.assertEqual(status, 0, err + out)
        [path] = self.benchmark_files()
        self.assertEqual(path.read_bytes(), first)
        self.assertEqual(self.runs_logged() - runs, made)

        real = benchmark_module.benchmark_document

        def stamped(*arguments, **keywords):
            return {**real(*arguments, **keywords), "written_ns": time.monotonic_ns()}

        varying = []
        with mock.patch.object(benchmark_module, "benchmark_document", stamped):
            for _ in range(2):
                self.fresh_store()
                status, out, err = self.main(*self.CONTROL, "--workers", "1")
                self.assertEqual(status, 0, err + out)
                varying.append(path.read_bytes())
        self.assertNotEqual(varying[0], varying[1])
        self.assertNotEqual(varying[0], first)
        # A sensitivity check of the comparison, not a determinism control: other inputs.
        other, _ = self.written("--seeds", "4,5,6")
        self.assertNotEqual(other, first)

    def test_c8_lockstep_and_one_after_another_write_the_same_file(self):
        """C8. The benchmark in lockstep rounds (every search's generation, then the next batch of
        every unstopped polish of every search) and, from a fresh store, one search after
        another (each search's rounds alone) write the same bytes and make the same runs. The
        rounds themselves differ (the known-bad: a file that recorded them, or the round count,
        would differ between the schedules)."""
        runs = self.runs_logged()
        (status, _), lockstep_rounds = self.rounds_of(self.command)
        self.assertEqual(status, 0)
        [path] = self.benchmark_files()
        lockstep, made = path.read_bytes(), self.runs_logged() - runs
        self.fresh_store()
        runs = self.runs_logged()
        (status, _), sequential_rounds = self.rounds_of(
            lambda: self.command(schedule=base_module.ONE_AFTER_ANOTHER)
        )
        self.assertEqual(status, 0)
        self.assertEqual(path.read_bytes(), lockstep)
        self.assertEqual(self.runs_logged() - runs, made)
        self.assertEqual(sorted(sum(lockstep_rounds, [])), sorted(sum(sequential_rounds, [])))
        self.assertNotEqual(lockstep_rounds, sequential_rounds)
        self.assertGreater(len(sequential_rounds), len(lockstep_rounds))

    def test_c8_the_rounds_are_lockstep(self):
        """The rounds, worked from the written records: the first holds the three searches'
        generation 1 in seed order; round 1 + t holds, search by search and start by start, the
        t-th set of every polish that has one. Known-bad: one search after another does not
        (its first round holds one search's generation alone)."""
        (status, _), rounds = self.rounds_of(self.command)
        self.assertEqual(status, 0)
        [path] = self.benchmark_files()
        document = json.loads(path.read_text())
        swarms = document["swarms"]
        expected = [[swarm["sets"][0] for swarm in swarms]]
        longest = max(len(record["sets"]) for swarm in swarms for record in swarm["polishes"])
        for t in range(longest):
            expected.append(
                [
                    record["sets"][t]
                    for swarm in swarms
                    for record in swarm["polishes"]
                    if len(record["sets"]) > t
                ]
            )
        self.assertEqual(rounds, expected)
        self.assertEqual(len({len(swarm["polishes"]) for swarm in swarms} - {0}), 1)
        self.fresh_store()
        (status, _), sequential = self.rounds_of(
            lambda: self.command(schedule=base_module.ONE_AFTER_ANOTHER)
        )
        self.assertEqual(status, 0)
        self.assertNotEqual(sequential, expected)
        self.assertEqual(sequential[0], [swarms[0]["sets"][0]])

    def test_c8_a_rerun_on_a_full_store_makes_no_run_and_the_same_bytes(self):
        """C8. A rerun on the full store rewrites the same bytes, and the fake Mimic's run log (a
        counting runner) shows no new run and no new set. Known-bad: the same counter shows the
        runs a benchmark that asks for more (a second iteration) makes."""
        first, _ = self.written()
        before = (self.runs_logged(), self.designs())
        again, _ = self.written()
        self.assertEqual(again, first)
        self.assertEqual((self.runs_logged(), self.designs()), before)
        self.written("--polish-max-iterations", "2")
        self.assertGreater(self.runs_logged(), before[0])

    def test_c8_a_runs_cap_of_one_stops_at_the_end_of_the_first_iteration(self):
        """C8. --polish-max-runs 1 (with two iterations allowed): every polish stops "runs cap"
        after exactly one iteration, which ran at least one run of its own; its rerun is identical
        and makes no run. Known-bad: the same benchmark without the cap makes a second iteration
        in every polish that did not converge or stop by its own rule."""
        capped, document = self.written("--polish-max-iterations", "2", "--polish-max-runs", "1")
        polishes = [record for swarm in document["swarms"] for record in swarm["polishes"]]
        self.assertTrue(polishes)
        for record in polishes:
            self.assertEqual(record["stop"]["reason"], "runs cap")
            self.assertEqual(len(record["iterations"]), 1)
            self.assertGreaterEqual(record["runs"], 1)
        runs = self.runs_logged()
        again, _ = self.written("--polish-max-iterations", "2", "--polish-max-runs", "1")
        self.assertEqual((again, self.runs_logged()), (capped, runs))
        _, uncapped = self.written("--polish-max-iterations", "2")
        for record in [r for swarm in uncapped["swarms"] for r in swarm["polishes"]]:
            self.assertEqual(len(record["iterations"]), 2, record["stop"])

    def test_c8_k_3_is_a_prefix_of_k_4_and_reuses_its_sets(self):
        """C8. A k = 4 benchmark (six particles, so four starts are found in every search), then a
        k = 3 one: each search's polish starts and polish records at k = 3 equal the first three
        at k = 4, its history equals k = 4's without start 4, and it stores no new set and makes
        no run (its sets are k = 4's). Known-bad: k = 3 at another separation shares no polish
        set (another <p>) and its starts after the first need not be k = 4's."""
        status, out, err = self.main(*self.CONTROL, "--size", "6", "--starts", "4")
        self.assertEqual(status, 0, err + out)
        [four_path] = self.benchmark_files()
        four = json.loads(four_path.read_text())
        before = (self.runs_logged(), self.set_names())
        status, out, err = self.main(*self.CONTROL, "--size", "6", "--starts", "3")
        self.assertEqual(status, 0, err + out)
        [three_path] = [p for p in self.benchmark_files() if p != four_path]
        three = json.loads(three_path.read_text())
        self.assertEqual((self.runs_logged(), self.set_names()), before)
        for big, small in zip(four["swarms"], three["swarms"], strict=True):
            self.assertEqual((big["polish_shortfall"], len(big["polishes"])), (0, 4))
            self.assertEqual(small["polish_starts"], big["polish_starts"][:3])
            self.assertEqual(small["polishes"], big["polishes"][:3])
            self.assertEqual(
                small["history"], [p for p in big["history"] if (p["start"] or 0) <= 3]
            )
        self.assertNotEqual(three_path.parent, four_path.parent)
        status, out, err = self.main(
            *self.CONTROL, "--size", "6", "--starts", "3", "--start-separation", "0.5"
        )
        self.assertEqual(status, 0, err + out)
        [other] = [p for p in self.benchmark_files() if p not in (four_path, three_path)]
        polish_sets = {
            name
            for swarm in json.loads(other.read_text())["swarms"]
            for record in swarm["polishes"]
            for name in record["sets"]
        }
        self.assertTrue(polish_sets)
        self.assertEqual(polish_sets & before[1], set())
        self.assertEqual(self.set_names() - before[1], polish_sets)

    def test_c7_a_foreign_stored_run_near_a_start_changes_nothing(self):
        """C7. The benchmark from nothing (bytes A); then, in a fresh store, a foreign run stored
        first (a one-row proposed set at seed 1's first polish start moved by 0.02 of the unit
        range, 0.05 of BOX, in the first parameter: within the polish's first fit radius, 2 x 0.10
        of the unit-cube box) and the benchmark run again: the same bytes A, and the foreign run is
        in no record. Known-bad: a polish whose model is fitted on every stored run (its own
        evaluations, the foreign run and every other search's runs within its fit radius) changes
        seed 1's start 1 polish."""
        first, document = self.written()
        start = document["swarms"][0]["polish_starts"][0]
        foreign = [start["unit"][name] for name in document["searched"]]
        step = 0.05 * (BOX[1] - BOX[0])
        foreign[0] += step if foreign[0] + step <= BOX[1] else -step
        self.fresh_store()
        drawn = searches_module.drawn_substeps(self.spec, SUBSTEPS, design_module.MAPPING_VERSION)
        write_proposed_design(self.spec, "foreign", [[*foreign, *drawn]], 0)
        ran = run_named_set(self.spec, "foreign", workers=1, report=lambda _: None)
        self.assertEqual(ran.status, 0)
        [(_, foreign_key)] = ran.rows
        [row] = stored_design(self.spec, self.store, "foreign").rows
        names = [f"u_{name}" for name in document["searched"]]
        self.assertEqual([float(row.value(n)) for n in names], foreign)
        again, document = self.written()
        self.assertEqual(again, first)
        keys = {p["key"] for s in document["swarms"] for p in s["history"]}
        self.assertNotIn(foreign_key, keys)

        with StoreLock(self.store):
            stored = [(foreign, foreign_key)] + [
                ([p["unit"][n] for n in document["searched"]], p["key"])
                for s in document["swarms"]
                for p in s["history"]
            ]
            extra = [
                (
                    np.array(unit, dtype=np.float64),
                    weighted_residuals(
                        self.fit, run_columns(self.spec, self.store, key, ["smf_z0"])
                    ),
                )
                for unit, key in stored
            ]

        class FittedOnStoredRuns(polish_module.TrustRegionPolish):
            """The known-bad: the stored runs join the polish's own evaluations before its first
            model is fitted (a point it already holds is not added twice)."""

            def _fit_set(self, base, radius):
                if not getattr(self, "_joined", False):
                    self._joined = True
                    for unit, residuals in extra:
                        key = tuple(float(v) for v in unit)
                        if key in self._index:
                            continue
                        self._index[key] = len(self._points)
                        self._points.append(unit.copy())
                        self._residuals.append(residuals.copy())
                        self._scores.append(float(np.sum(residuals**2)))
                        self._evaluations.append(
                            polish_module.TrrEvaluation(0, 0, "start", key, math.inf, None, True)
                        )
                return super()._fit_set(base, radius)

        hashes = mock.patch.object(searches_module, "polish_hash", lambda *arguments: "0" * 12)
        self.fresh_store()
        with mock.patch.object(search_module, "TrustRegionPolish", FittedOnStoredRuns), hashes:
            status, out, err = self.main(*self.CONTROL)
        self.assertEqual(status, 0, err + out)
        variant = json.loads(
            [p for p in self.benchmark_files() if self.settings_of(p) == ()][0].read_text()
        )
        good = json.loads(first)["swarms"][0]
        bad = variant["swarms"][0]
        self.assertEqual(bad["polish_starts"][0]["key"], good["polish_starts"][0]["key"])
        self.assertNotEqual(
            [p["unit"] for p in bad["history"] if p["start"] == 1],
            [p["unit"] for p in good["history"] if p["start"] == 1],
        )

    def test_a_batch_with_nothing_new_stores_no_set(self):
        """A polish whose first iteration asks for nothing new (its repair proposes only its
        iterate, a point it holds, which de-duplication drops; with no fit point its model is zero,
        so every ladder trial is the iterate too): that iteration stores no set, and the next
        batch, iteration 2's repair, is -p02, so each polish's sets are -p01 to -pNN without a gap.
        Known-bad: the unchanged polish stores a set for iteration 1's repair, so its second
        iteration's repair is not -p02."""

        class FirstIterationEmpty(polish_module.TrustRegionPolish):
            def _repair(self, base, fit, delta, radius, free, at_low, at_high):
                if not self._iterations:
                    return [self._points[base].copy()]
                return super()._repair(base, fit, delta, radius, free, at_low, at_high)

        def check(document, first_iteration_empty):
            for swarm in document["swarms"]:
                for record in swarm["polishes"]:
                    iterations = record["iterations"]
                    asked = sum((it["repair"] > 0) + (it["ladder"] > 0) for it in iterations)
                    self.assertEqual(record["batches"], 1 + asked)
                    prefix = record["sets"][0][:-2]
                    self.assertEqual(
                        record["sets"], [f"{prefix}{b:02d}" for b in range(1, 2 + asked)]
                    )
                    points = [p for p in swarm["history"] if p["start"] == record["start"]]
                    self.assertEqual({p["batch"] for p in points}, set(range(1, 2 + asked)))
                    second = [p for p in points if p["batch"] == 2]
                    self.assertEqual({p["role"] for p in second}, {"repair"})
                    # -p02 is iteration 2's repair when iteration 1 asked for nothing, iteration
                    # 1's otherwise.
                    which = 1 if first_iteration_empty else 0
                    self.assertEqual(len(second), iterations[which]["repair"])
                    empty = (iterations[0]["repair"], iterations[0]["ladder"]) == (0, 0)
                    self.assertEqual(empty, first_iteration_empty)

        with mock.patch.object(search_module, "TrustRegionPolish", FirstIterationEmpty):
            _, document = self.written("--polish-max-iterations", "2")
        check(document, True)
        self.fresh_store()
        _, unchanged = self.written("--polish-max-iterations", "2")
        check(unchanged, False)


class TestBenchmarkWithMimic(unittest.TestCase):
    """A real ``benchmark`` with this repository's ``./mimic`` on the test spec's mini-Millennium
    box (skipped, with the reason, where ``./mimic`` is not built for sage16 on mini-Millennium or
    its tree files are absent: the store test's probe): the fixture emulator and region directory
    of :class:`BenchmarkCase`, three searches of 2 particles and 1 batch,
    each polishing one start for one iteration. Every polish evaluation is a verified, reduced
    run; each polish's start re-reads its search's best swarm run (the same key, so no new run);
    and the best run's weighted residuals' sum of squares is its recorded score to a relative
    1e-12."""

    @classmethod
    def setUpClass(cls):
        cls.root = require_mimic_executable()
        cls.base = class_tmp_path(cls)
        test_store.TestStoreWithMimic._probe.__func__(cls)

    def test_a_polished_benchmark_on_the_real_model(self):
        raw = raw_mini_spec()
        raw["store"] = str(self.base / "store")
        spec_path = self.base / "spec.yaml"
        spec_path.write_text(yaml.safe_dump(raw, sort_keys=False))
        spec = load_calibration_spec(spec_path, self.root)
        fit_path = self.base / "fit.yaml"
        fit_path.write_text(yaml.safe_dump(mini_fit(), sort_keys=False))
        fit = load_fit_definition(fit_path, spec)
        label = [o.column.label for o in fit.observed("smf_z0")][0]
        emulator = save_fixture_emulator(
            spec, {("smf_z0", label): lambda v: v["u_SubSteps"]}, points=16
        )
        region = write_region_directory(
            spec.store / "regions" / "fixture", spec, fit, emulator, free=BenchmarkCase.FREE
        )
        training = SimpleNamespace(identity=BenchmarkCase.FIXTURE_TRAINING)
        argv = ["benchmark", "--spec", str(spec_path), "--fit", str(fit_path)]
        argv += ["--emulator", emulator, "--region", str(region), "--size", "2"]
        argv += ["--generations", "1", "--starts", "1", "--polish-max-iterations", "1"]
        argv += ["--workers", "4"]
        out = io.StringIO()
        with mock.patch.object(region_module, "training_data", return_value=training):
            with mock.patch.object(cli, "REPO_ROOT", self.root), contextlib.redirect_stdout(out):
                status = cli.main(argv)
        self.assertEqual(status, 0, out.getvalue()[-3000:])
        [path] = sorted((spec.store / "benchmarks").glob("*/benchmark.json"))
        document = json.loads(path.read_text())
        self.assertEqual(document["format_version"], BENCHMARK_FORMAT_VERSION)
        identity = reducer_set_identity(spec, load_mimic_helpers(self.root))
        free = len(spec.parameters.searched)  # a search's box is the whole unit cube
        for swarm in document["swarms"]:
            [record] = swarm["polishes"]
            self.assertEqual(len(record["iterations"]), 1)
            history = swarm["history"]
            swarm_points = [p for p in history if p["phase"] == "swarm"]
            polish_points = [p for p in history if p["phase"] == "polish"]
            self.assertEqual(len(swarm_points), 2)
            self.assertEqual(record["evaluations"], len(polish_points))
            self.assertLessEqual(len(polish_points), 1 + 2 * free + 4)
            best_swarm = min(swarm_points, key=lambda point: point["score"])
            self.assertEqual(polish_points[0]["key"], best_swarm["key"])
            self.assertEqual(polish_points[0]["set"], record["sets"][0])
            for point in polish_points:
                stored = read_record(spec.store, point["key"])
                self.assertEqual(stored["status"], "verified")
                self.assertIn(identity, stored["reductions"])
        best = document["best"]
        with StoreLock(spec.store):
            columns = run_columns(spec, spec.store, best["key"], ["smf_z0"])
        total = float(np.sum(weighted_residuals(fit, columns) ** 2))
        self.assertLessEqual(abs(total - best["score"]), 1e-12 * best["score"])


COMMAND_MODULES = {"benchmark", "check", "confirm", "searches"}


def command_modules_imported(source: str) -> set[str]:
    """The names among :data:`COMMAND_MODULES` that ``source`` imports from ``mimic_bench``."""
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and node.module:
            parts = node.module.split(".")
            if parts[0] == "mimic_bench":
                found.update(parts[1:2] or [alias.name for alias in node.names])
        elif isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                if parts[0] == "mimic_bench":
                    found.update(parts[1:2])
    return found & COMMAND_MODULES


class TestImportBoundary(unittest.TestCase):
    """``rescore`` and ``report`` read the score and the benchmark file without importing a
    command module or the searches, so the commands can import them without a cycle."""

    def test_known_good_rescore_and_report_import_no_command_module(self):
        package = Path(__file__).resolve().parents[1] / "mimic_bench"
        for name in ("rescore", "report"):
            with self.subTest(module=name):
                source = (package / f"{name}.py").read_text(encoding="utf-8")
                self.assertEqual(command_modules_imported(source), set())

    def test_known_bad_each_way_of_importing_a_command_module_is_flagged(self):
        for source in (
            "import mimic_bench.benchmark",
            "from mimic_bench.confirm import compare_runs",
            "from mimic_bench import check",
            "from mimic_bench.searches import run_searches",
        ):
            with self.subTest(source=source):
                self.assertEqual(len(command_modules_imported(source)), 1)


if __name__ == "__main__":
    unittest.main()
