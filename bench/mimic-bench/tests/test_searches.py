"""The searches a benchmark runs (:mod:`mimic_bench.searches`): ``run_searches`` on a fake Mimic
root, the faces of the search box and the reason a failed run gives.
"""

import json
import os
import sys
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.polish as polish_module  # noqa: E402
import mimic_bench.searches as searches_module  # noqa: E402
from common import MALFORMED_ATTEMPTS, malform_record, tmp_path, write_store_run  # noqa: E402
from mimic_bench.benchmark import load_region_inputs  # noqa: E402
from mimic_bench.benchmark_base import BenchmarkError  # noqa: E402
from mimic_bench.scoring import score, weighted_residuals  # noqa: E402
from mimic_bench.searches import (  # noqa: E402
    faces_of,
    polish_set_name,
    run_searches,
    swarm_hash,
    swarm_set_name,
)
from mimic_bench.store import load_record, malformed_record, unreadable_record
from mimic_bench.store_files import StoreLock
from mimic_bench.swarm import minimise  # noqa: E402
from mimic_bench.training import run_columns  # noqa: E402
from test_benchmark import SUBSTEPS, BenchmarkCase, write_region_directory  # noqa: E402


class TestRunSearches(BenchmarkCase):
    def region_inputs(self):
        with StoreLock(self.store):
            return load_region_inputs(
                self.region, self.spec, self.fit, self.emulator, self.identity
            )

    def searched(self, seeds, size, generations, **settings):
        region, posterior = self.region_inputs()
        ran = run_searches(
            self.spec,
            self.store,
            self.fit,
            region,
            posterior,
            seeds,
            size,
            generations,
            workers=3,
            report=str,
            **settings,
        )
        return region, posterior, ran

    def test_known_good_the_swarm_phase_through_the_store(self):
        """One search of size 3 and 3 batches: its swarm starts are the posterior draws the starts
        stream (the first of the seed's SeedSequence children) chooses, clipped to the unit
        cube (worked here from the seed, as the swarm drew them before the polishes), and replaying
        its scores through :func:`mimic_bench.swarm.minimise`, seeded from the second child, asks
        for exactly the points it stored; its generations' inert seeds are the third child's
        words; each batch is the set sw-<g>-s9-gNN, every row at the region's SubSteps, and every
        point a stored run scored by its reduction, its weighted residuals' sum of squares its
        score."""
        region, posterior, ran = self.searched((9,), 3, 3, starts=1, polish_max_iterations=1)
        [result] = ran.searches
        # The starts are drawn from the draws' searched coordinates only: the stored chain's
        # last column, the inert coordinate, is not a run-file parameter.
        stored = np.load(self.region / "posterior-draws.npz")["chain"]
        names = [parameter.name for parameter in self.spec.parameters.searched]
        self.assertEqual(stored.shape[2], len(names) + 1)
        np.testing.assert_array_equal(posterior.chain, stored[:, :, : len(names)])
        starts_stream, swarm_stream, inert_stream = np.random.SeedSequence(9).spawn(3)
        samples = posterior.samples
        chosen = np.random.default_rng(starts_stream).choice(samples.shape[0], 3, replace=False)
        box = np.asarray(self.cube(region))
        expected = np.clip(samples[chosen], box[:, 0], box[:, 1])
        swarm = [p for p in result.history if p.phase == "swarm"]
        self.assertEqual(list(result.starts), [tuple(r) for r in expected])
        self.assertEqual([p.unit for p in swarm[:3]], [tuple(r) for r in expected])
        scores = {}
        for point in swarm:
            scores.setdefault(point.generation, []).append(point.score)
        asked = []

        def replay(X):
            asked.append([tuple(row) for row in X.tolist()])
            return scores[len(asked)]

        seed = int(swarm_stream.generate_state(1, dtype=np.uint32)[0])
        minimise(replay, self.cube(region), 3, 2, expected, seed)
        self.assertEqual(asked, [[p.unit for p in swarm if p.generation == g] for g in (1, 2, 3)])
        self.assertEqual(
            list(result.inert_seeds),
            [int(w) for w in inert_stream.generate_state(3, dtype=np.uint32)],
        )
        self.assertEqual(result.sets, tuple(swarm_set_name(result.hash, 9, g) for g in (1, 2, 3)))
        self.assertEqual(
            [p.set_name for p in swarm], [result.sets[p.generation - 1] for p in swarm]
        )
        self.assertEqual({p.substeps for p in result.history}, {SUBSTEPS})
        self.assertEqual(
            {(p.phase, p.start, p.batch, p.role) for p in swarm},
            {("swarm", None, g, "generation") for g in (1, 2, 3)},
        )
        with StoreLock(self.store):
            for point in result.history:
                columns = run_columns(self.spec, self.store, point.key, ["smf_z0"])
                self.assertEqual(score(self.fit, columns).total, point.score)
                total = float(np.sum(weighted_residuals(self.fit, columns) ** 2))
                self.assertLessEqual(abs(total - point.score), 1e-12 * point.score)
        self.assertEqual(result.failed, ())
        self.assertEqual(ran.rounds, 3 + len(result.polishes[0].sets))

    def test_a_search_runs_over_the_unit_cube_whatever_the_regions_box(self):
        """A region whose bounding box is [0.4, 0.6] on every parameter: the box handed to every
        ``Search``, each ``SwarmRun.bounds``, its record and the stored sets' provenance are the
        unit cube. Known-bad control: the set names hash that cube, not the region's box (the
        name a search over the box had)."""
        names = [parameter.name for parameter in self.spec.parameters.searched]
        ranges = [{"name": name, "scale": "linear", "unit": [0.4, 0.6]} for name in names]
        narrow = write_region_directory(
            self.store / "regions" / "narrow",
            self.spec,
            self.fit,
            self.emulator,
            changes={"ranges": ranges},
        )
        with StoreLock(self.store):
            region, posterior = load_region_inputs(
                narrow, self.spec, self.fit, self.emulator, self.identity
            )
        self.assertEqual(region.bounds, ((0.4, 0.6),) * len(names))
        cube = self.cube(region)
        boxes = []
        real = searches_module.Search

        def spying(bounds, *args, **kwargs):
            boxes.append(bounds)
            return real(bounds, *args, **kwargs)

        with mock.patch.object(searches_module, "Search", spying):
            ran = run_searches(
                self.spec,
                self.store,
                self.fit,
                region,
                posterior,
                (9,),
                2,
                1,
                starts=1,
                polish_max_iterations=1,
                workers=3,
                report=str,
            )
        [result] = ran.searches
        self.assertEqual(boxes, [cube])
        self.assertEqual(result.bounds, cube)
        self.assertEqual(result.as_json()["bounds"], [[0.0, 1.0]] * len(names))
        args = (self.fit.identity, region.sha256, posterior.sha256, 2, 1)
        self.assertEqual(result.hash, swarm_hash(*args, cube))
        self.assertNotEqual(result.hash, swarm_hash(*args, region.bounds))
        design = json.loads((self.store / "designs" / f"{result.sets[0]}.json").read_text())
        self.assertEqual(design["provenance"]["settings"]["bounds"], [[0.0, 1.0]] * len(names))

    def test_known_good_a_polish_through_the_store(self):
        """One search of size 2 and 2 batches polishing one start for at most two iterations. The
        start is the lowest swarm point; the polish's first set, sw-<p>-s7-k1-p01, re-reads it (its
        key, no new run). Its sets are -k1-p01 to -k1-pNN, NN its batches, each with an inert seed
        the per-start stream gives (the fourth SeedSequence child spawned once, worked here) and
        a provenance naming its start, batch, iteration and role and neither k nor the caps. The
        polish's evaluations are those :func:`mimic_bench.polish.run` makes from the start on the
        stored runs' weighted residuals (each point's run looked up by its coordinates), and the
        runs it counts are the runs the fake Mimic logged in the polish's rounds."""
        real = searches_module.run_round
        logged = []

        def counting(spec, sets, **keywords):
            before = self.runs_logged()
            try:
                return real(spec, sets, **keywords)
            finally:
                logged.append(([entry.name for entry in sets], self.runs_logged() - before))

        with mock.patch.object(searches_module, "run_round", counting):
            region, _, ran = self.searched((7,), 2, 2, starts=1, polish_max_iterations=2)
        [result] = ran.searches
        swarm = [p for p in result.history if p.phase == "swarm"]
        polished = [p for p in result.history if p.phase == "polish"]
        [(j, start)] = result.polish_starts
        self.assertEqual(j, 1)
        self.assertIs(start, min(swarm, key=lambda point: point.score))
        [record] = result.polishes
        batches = record.result.batches
        names = [polish_set_name(result.polish_hash, 7, 1, b) for b in range(1, batches + 1)]
        self.assertEqual(record.sets, tuple(names))
        first = polished[0]
        self.assertEqual(
            (first.set_name, first.generation, first.start, first.batch, first.role),
            (names[0], None, 1, 1, "start"),
        )
        self.assertEqual((first.unit, first.key, first.score), (start.unit, start.key, start.score))
        rounds = {tuple(sets): runs for sets, runs in logged}
        self.assertEqual(rounds[(names[0],)], 0)
        self.assertEqual([sets for sets, _ in logged[2:]], [[name] for name in names])
        stream = np.random.SeedSequence(7).spawn(4)[3].spawn(1)[0]
        words = [int(w) for w in stream.generate_state(batches, dtype=np.uint32)]
        self.assertEqual(list(record.inert_seeds), words)
        for name, seed, b in zip(
            record.sets, record.inert_seeds, range(1, batches + 1), strict=True
        ):
            provenance = json.loads((self.store / "designs" / f"{name}.json").read_text())
            provenance = provenance["provenance"]
            self.assertEqual(
                {k: provenance[k] for k in ("phase", "start", "polish_batch", "inert_seed")},
                {"phase": "polish", "start": 1, "polish_batch": b, "inert_seed": seed},
            )
            self.assertEqual(provenance["role"], [p.role for p in polished if p.batch == b][0])
            text = json.dumps(provenance)
            for absent in ("starts", "max_iterations", "max_runs"):
                self.assertNotIn(absent, text)
        with StoreLock(self.store):
            stored = {
                p.unit: weighted_residuals(
                    self.fit, run_columns(self.spec, self.store, p.key, ["smf_z0"])
                )
                for p in result.history
            }
        swarm_units = {p.unit for p in swarm}
        replayed = polish_module.run(
            start.unit,
            lambda X: np.array([stored[tuple(x)] for x in X.tolist()]),
            self.cube(region),
            max_iterations=2,
            reused=lambda X: [tuple(x) in swarm_units for x in X.tolist()],
        )
        self.assertEqual([e.point for e in replayed.evaluations], [p.unit for p in polished])
        self.assertEqual([e.batch for e in replayed.evaluations], [p.batch for p in polished])
        self.assertEqual(replayed.stop, record.result.stop)
        self.assertEqual(replayed.iterations, record.result.iterations)
        self.assertEqual(record.result.runs, sum(runs for _, runs in logged[2:]))
        self.assertIs(result.best, min(result.history, key=lambda point: point.score))

    def test_known_bad_a_setting_out_of_range_is_refused(self):
        """run_searches refuses repeated seeds, an unknown schedule and each search setting out
        of range before anything is stored or run."""
        region, posterior = self.region_inputs()
        cases = (
            (dict(seeds=(1, 1)), BenchmarkError, r"seeds.*\(1, 1\)"),
            (dict(seeds=(1,), schedule="sideways"), ValueError, "schedule 'sideways'"),
            (dict(seeds=(1,), starts=0), BenchmarkError, "--starts.*found 0"),
            (dict(seeds=(1,), start_separation=0.0), BenchmarkError, "--start-separation.*0.0"),
            (
                dict(seeds=(1,), polish_max_iterations=50),
                BenchmarkError,
                "--polish-max-iterations.*found 50",
            ),
            (dict(seeds=(1,), polish_max_runs=0), BenchmarkError, "--polish-max-runs.*found 0"),
        )
        for arguments, error, named in cases:
            with self.subTest(arguments=arguments):
                with self.assertRaisesRegex(error, named):
                    run_searches(
                        self.spec, self.store, self.fit, region, posterior, size=2, **arguments
                    )
        self.assertEqual((self.designs(), self.runs_logged()), ({}, 0))


class TestFacesOf(unittest.TestCase):
    def test_the_boundary_of_each_face(self):
        """At most 0.01 of the unit range from 0 is the lower face and at least 0.99 the upper;
        anything between is on neither."""
        units = [0.0, 0.01, 0.0101, 0.5, 0.9899, 0.99, 1.0]
        names = [f"p{i}" for i in range(len(units))]
        self.assertEqual(
            list(faces_of(units, names).values()),
            ["lower", "lower", None, None, None, "upper", "upper"],
        )


class TestFailureReason(unittest.TestCase):
    """The benchmark's failure-reason formatter reads a run record's attempts as the store
    does: a malformed record (each shape) gives the store's named reason, never an exception. The
    reason, which benchmark.json records, names the record relative to the store, so it is the same
    however the store's path is spelled; the run command's own message keeps the full path."""

    def test_known_good_and_known_bad_records(self):
        base = tmp_path(self)
        store = base / "store"
        link = base / "link"
        link.symlink_to(base, target_is_directory=True)
        spellings = (store, link / "store", store / ".." / "store")
        key = "a" * 64
        reason = searches_module._failure_reason
        self.assertEqual(reason(store, key, "the run's own"), "the run's own")
        write_store_run(store, key, [("s", "s-0000")], {}, "f" * 64, status="unverified")
        for spelled in spellings:
            self.assertEqual(reason(spelled, key, None), "unverified: no failure recorded")
        path = store / "runs" / key / "record.json"
        original = path.read_bytes()
        for shape in MALFORMED_ATTEMPTS:
            with self.subTest(shape=shape):
                written = malform_record(store, key, shape)
                texts = {reason(spelled, key, "fallback") for spelled in spellings}
                self.assertEqual(len(texts), 1, texts)
                [text] = texts
                self.assertTrue(
                    text.startswith(f"malformed run record: runs/{key}/record.json ("), text
                )
                self.assertNotIn(str(base), text)
                full = malformed_record(store, key, json.loads(path.read_text()))
                self.assertTrue(full.startswith(f"malformed run record: {path} ("), full)
                self.assertEqual(path.read_bytes(), written)
                path.write_bytes(original)

    def test_an_unreadable_record_is_named_relative_to_the_store(self):
        """A record that cannot be read gives the store's ``unreadable run record`` reason with
        the record relative to the store, the same for every spelling of the store's path (known
        bad: the absolute path, which differs between spellings); the store's own message keeps
        the full path."""
        base = tmp_path(self)
        store = base / "store"
        link = base / "link"
        link.symlink_to(base, target_is_directory=True)
        spellings = (store, link / "store", store / ".." / "store")
        key = "a" * 64
        write_store_run(store, key, [("s", "s-0000")], {}, "f" * 64, status="unverified")
        path = store / "runs" / key / "record.json"
        path.write_text("{")
        texts = {searches_module._failure_reason(spelled, key, "fallback") for spelled in spellings}
        self.assertEqual(len(texts), 1, texts)
        [text] = texts
        self.assertTrue(text.startswith(f"unreadable run record: runs/{key}/record.json ("), text)
        self.assertNotIn(str(base), text)
        record, problem = load_record(store, key)
        self.assertIsNone(record)
        full = unreadable_record(store, key, problem)
        self.assertTrue(full.startswith(f"unreadable run record: {path} ("), full)
