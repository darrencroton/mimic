"""``predict`` (:mod:`mimic_bench.predict`): the band an emulator predicts over a region's posterior
and, with ``--confirm``, that band tested against real runs at posterior draws, judging nothing.

* The pure functions are checked on hand-built predictions: the two bands of a two-draw stub equal
  the hand-computed values, a hand-worked case shows rows of one run key counting as one cluster,
  and a known-good and a known-bad band (values drawn from the mixture itself, judged against it and
  against a band narrowed fourfold) show that the reported rate detects a bad band.
* The command runs on :class:`fixtures.ReportCase`'s stored outputs (its fake Mimic, emulator and
  posterior), copied into a store of each test's own: no run without ``--confirm``, a confirmation
  whose draws include two that plan one run key, its guards, its refusals and its bytes.
"""

import dataclasses
import hashlib
import json
import math
import os
import re
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import yaml
from scipy.optimize import brentq
from scipy.special import ndtr, ndtri

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.predict as predict_module  # noqa: E402
import mimic_bench.region as region_module  # noqa: E402
from common import (  # noqa: E402
    FAKE_MIMIC_MODE,
    in_process_mimic,
    rebuild_fake_mimic,
    tmp_path,
)
from fixtures import ReportCase  # noqa: E402
from mimic_bench.calibration_spec import STORE_ENV  # noqa: E402
from mimic_bench.capture import tree_files  # noqa: E402
from mimic_bench.multi_emulator import Prediction, load_emulator  # noqa: E402
from mimic_bench.predict import (  # noqa: E402
    CENTRAL,
    PredictError,
    band_entries,
    clustered_rate,
    judge_pairs,
    mixture_pit,
    mixture_quantiles,
)
from mimic_bench.provenance import sha256_bytes  # noqa: E402
from mimic_bench.sensitivity import statistic_infos  # noqa: E402
from mimic_bench.store_inputs import Lineage, read_lineage, write_lineage  # noqa: E402
from mimic_bench.training import Unsupported  # noqa: E402

LEVELS = (0.68, 0.9, 0.9974)

COLUMN = type("Column", (), {"statistic": "s", "label": "c"})()
"""A one-column stand-in: :func:`band_entries` and :func:`judge_pairs` read only these two names."""


def prediction_of(mean, total_variance, nugget=0.05) -> Prediction:
    """One column's prediction at draws with the given means, ``var_emu + nugget`` the total."""
    mean = np.asarray(mean, dtype=np.float64).reshape(-1, 1)
    var_emu = np.full_like(mean, total_variance - nugget)
    return Prediction((COLUMN,), mean, var_emu, np.array([nugget]))


def mixture_root(mean, sd, p) -> float:
    """The mixture's p-quantile found independently of the bisection (Brent on its CDF)."""
    mean = np.asarray(mean, dtype=np.float64)
    return brentq(lambda x: float(np.mean(ndtr((x - mean) / sd))) - p, -50, 50, xtol=1e-13)


class TestBands(unittest.TestCase):
    """The parameter band and the predictive band of a one-column, two-draw prediction."""

    def test_known_good_two_equal_normals_give_the_normal_quantiles(self):
        entries = band_entries(prediction_of([0.3, 0.3], 0.25), LEVELS)
        self.assertEqual((entries[0]["statistic"], entries[0]["label"]), ("s", "c"))
        self.assertAlmostEqual(entries[0]["median"], 0.3, places=12)
        for band in entries[0]["bands"]:
            tail = (1.0 - band["level"]) / 2.0
            self.assertEqual(band["parameter"], [0.3, 0.3])
            expected = [0.3 + 0.5 * ndtri(tail), 0.3 + 0.5 * ndtri(1.0 - tail)]
            np.testing.assert_allclose(band["predictive"], expected, rtol=0, atol=1e-9)

    def test_known_good_two_shifted_normals_give_the_mixture_root(self):
        [entry] = band_entries(prediction_of([0.0, 2.0], 0.25), LEVELS)
        self.assertAlmostEqual(entry["median"], 1.0, places=12)  # symmetric about the two means
        for band in entry["bands"]:
            tail = (1.0 - band["level"]) / 2.0
            np.testing.assert_allclose(band["parameter"], [2 * tail, 2 * (1 - tail)], atol=1e-12)
            expected = [mixture_root([0.0, 2.0], 0.5, p) for p in (tail, 1.0 - tail)]
            np.testing.assert_allclose(band["predictive"], expected, rtol=0, atol=1e-9)
        # The shifted mixture is wider than either normal: the control that the roots differ.
        self.assertGreater(entry["bands"][1]["predictive"][1], 2.0 + 0.5 * ndtri(0.5))

    def test_the_pit_is_the_mean_of_the_normal_cdfs(self):
        pit = mixture_pit(1.0, np.array([0.0, 2.0]), np.array([0.25, 0.25]))
        self.assertAlmostEqual(pit, 0.5 * (ndtr(2.0) + ndtr(-2.0)), places=15)
        self.assertEqual(mixture_pit(0.3, np.array([0.3, 0.3]), np.array([1.0, 1.0])), 0.5)

    def test_the_quantiles_and_the_pit_invert_each_other(self):
        rng = np.random.default_rng(1)
        mean, variance = rng.normal(size=50), rng.uniform(0.5, 2.0, size=50)
        quantiles = mixture_quantiles(mean, variance, [0.05, 0.5, 0.95])
        pits = [mixture_pit(x, mean, variance) for x in quantiles]
        np.testing.assert_allclose(pits, [0.05, 0.5, 0.95], rtol=0, atol=1e-12)


class TestRates(unittest.TestCase):
    """The reported rate and its run-clustered interval."""

    def test_rows_that_share_a_run_key_are_one_cluster(self):
        """Hand-worked: runs A (two rows inside), B (one outside), C (one inside): p = 3/4 over 3
        clusters, variance 1.5 * (0.25 + 0.5625 + 0.0625) / 16; as four clusters it would be
        0.0625."""
        rate = clustered_rate([True, True, False, True], ["A", "A", "B", "C"], CENTRAL)
        sd = math.sqrt(1.5 * 0.875 / 16)
        self.assertEqual((rate["pairs"], rate["runs"], rate["nominal"]), (4, 3, CENTRAL))
        self.assertAlmostEqual(rate["observed"], 0.75)
        self.assertAlmostEqual(rate["interval"][0], 0.75 - 1.96 * sd)
        self.assertEqual(rate["interval"][1], 1.0)  # clipped
        own = clustered_rate([True, True, False, True], ["A", "B", "C", "D"], CENTRAL)
        self.assertAlmostEqual(own["interval"][0], 0.75 - 1.96 * 0.25)

    def test_a_single_run_has_no_interval(self):
        self.assertIsNone(clustered_rate([True, False], ["A", "A"], CENTRAL)["interval"])

    def test_a_column_without_a_run_value_is_listed_and_never_judged(self):
        prediction = prediction_of([0.0, 1.0], 1.0)
        pairs, missing = judge_pairs(
            prediction, ["a", "b"], {"a": {("s", "c"): (0.2, 0.1)}, "b": {}}
        )
        self.assertEqual([p["run"] for p in pairs], ["a"])
        self.assertEqual([(m["run"], m["row"]) for m in missing], [("b", 1)])
        z = (0.2 - 0.0) / math.sqrt(1.0 + 0.1)  # var_emu + nugget + V_run, at the pair's own draw
        self.assertAlmostEqual(pairs[0]["z"], z)
        # The pit is taken in the mixture with V_run added to every component: variance 1.1.
        self.assertEqual(
            pairs[0]["pit"], mixture_pit(0.2, np.array([0.0, 1.0]), np.full(2, 1.0 + 0.1))
        )

    def test_the_rate_is_judged_against_a_band_with_the_run_s_noise(self):
        """A perfectly calibrated emulator (every run drawn from its own draw's ``N(mu_j, var +
        V_run)``, with ``V_run`` equal to the band variance; 40 runs of 4 columns, 160 pairs)
        read through :func:`judge_pairs`: its interval about the 90% rate contains 0.90. The same
        pairs judged without ``V_run`` (the earlier calculation) read far below it."""
        rng = np.random.default_rng(7)
        draws, runs, noise = 200, 40, 1.0
        columns = tuple(
            type("Column", (), {"statistic": "s", "label": f"c{c}"})() for c in range(4)
        )
        mean = rng.normal(0.0, 0.1, size=(draws, len(columns)))
        prediction = Prediction(columns, mean, np.full(mean.shape, 0.95), np.full(4, 0.05))
        keys = [f"run{j}" for j in range(runs)]
        values = {
            key: {
                ("s", column.label): (mean[j, c] + rng.normal() * math.sqrt(1.0 + noise), noise)
                for c, column in enumerate(columns)
            }
            for j, key in enumerate(keys)
        }
        pairs, missing = judge_pairs(prediction, keys, values)
        self.assertEqual((len(pairs), missing), (runs * 4, []))
        runs_of = [p["run"] for p in pairs]
        honest = clustered_rate([p["inside"] for p in pairs], runs_of, CENTRAL)
        tail = (1.0 - CENTRAL) / 2.0
        earlier = [
            tail <= mixture_pit(p["y"], mean[:, int(p["label"][1:])], np.ones(draws)) <= 1.0 - tail
            for p in pairs
        ]
        old = clustered_rate(earlier, runs_of, CENTRAL)
        self.assertLessEqual(honest["interval"][0], CENTRAL)
        self.assertGreaterEqual(honest["interval"][1], CENTRAL)
        self.assertLess(old["interval"][1], CENTRAL)


DRAWS = 40
CONFIRM = 10


class PredictCase(ReportCase):
    """The report's stored outputs, each test on a copy of their store of its own."""

    def setUp(self):
        self.enterContext(in_process_mimic())
        self.mine = tmp_path(self) / "store"
        shutil.copytree(self.store, self.mine)
        self.directory = self.mine / "regions" / self.region.name
        self.designs = self.mine / "designs"

    def predict(self, *options, region=None, fit=None):
        return self.main(
            "--store",
            str(self.mine),
            "predict",
            "--spec",
            str(self.spec_path),
            "--fit",
            str(fit or self.fit_path),
            "--region",
            str(region or self.directory),
            *options,
        )

    def written(self, directory=None) -> list:
        return sorted((directory or self.directory).glob("predict-*.json"))

    def stored_sets(self) -> list:
        return sorted(path.name for path in self.designs.iterdir())

    def runs_stored(self) -> list:
        return sorted(os.listdir(self.mine / "runs"))

    def document(self) -> dict:
        [path] = self.written()
        return json.loads(path.read_text())

    def refused(self, *options, **keywords) -> str:
        before = (self.stored_sets(), self.runs_stored(), self.runs_logged())
        status, _, err = self.predict(*options, **keywords)
        self.assertEqual(status, 1, err)
        self.assertEqual(self.written(), [])
        self.assertEqual((self.stored_sets(), self.runs_stored(), self.runs_logged()), before)
        return err

    def colliding_seed(self) -> int:
        """A seed whose first CONFIRM of DRAWS draws include two that plan one run key (equal
        searched coordinates: the chain repeats a point where a walker's move is rejected)."""
        chain = np.load(self.directory / "posterior-draws.npz")["chain"]
        rows = chain.reshape(-1, chain.shape[-1])[:, : len(self.spec.parameters.searched)]
        for seed in range(500):
            chosen = np.random.default_rng(seed).choice(len(rows), size=DRAWS, replace=False)
            if len({tuple(row) for row in rows[chosen[:CONFIRM]]}) == CONFIRM - 1:
                return seed
        self.fail("no seed gives exactly one repeated run key among the confirmed draws")


class TestBand(PredictCase):
    """No ``--confirm``: a band, with no run and no stored set."""

    def test_it_writes_a_band_per_supported_column_and_runs_nothing(self):
        before = (self.stored_sets(), self.runs_stored(), self.runs_logged())
        status, out, err = self.predict("--draws", str(DRAWS))
        self.assertEqual(status, 0, err)
        self.assertEqual((self.stored_sets(), self.runs_stored(), self.runs_logged()), before)
        document = self.document()
        supported = load_emulator(self.mine, self.emulator).supported
        self.assertEqual(
            [(c["statistic"], c["label"]) for c in document["columns"]], list(supported)
        )
        for entry in document["columns"]:
            self.assertEqual([b["level"] for b in entry["bands"]], list(document["levels"]))
            for band in entry["bands"]:
                self.assertLessEqual(band["predictive"][0], band["predictive"][1])
        self.assertIsNone(document["confirm"])
        self.assertEqual(document["stored_thinning"], 1)
        recorded = json.loads((self.directory / "region.json").read_text())
        self.assertEqual(document["validation"], recorded["validation"])
        self.assertIn(f"validation: {recorded['validation']['status']}", out)
        self.assertIn(f"wrote {self.written()[0]}", out)
        stored = json.loads((self.directory / "posterior.json").read_text())["convergence"]
        self.assertEqual(
            document["convergence"],
            {
                "converged": stored["converged"],
                "short": [s["name"] for s in stored["shortfall"]],
                "draws_short": stored["draws_short"],
                "settled": stored["settled"],
            },
        )
        units = {i.name: i.output_space for i in statistic_infos(self.spec)}
        table = self.written()[0].with_suffix(".md").read_text()
        self.assertIn(f"Validation: {recorded['validation']['status']}. Posterior: ", table)
        for entry in document["columns"]:
            self.assertEqual(entry["unit"], units[entry["statistic"]])
            low, high = entry["bands"][0]["predictive"]
            self.assertTrue(low <= entry["median"] <= high)
            self.assertIn(f"| {entry['label']} | {entry['unit']} | {entry['median']:.4g} |", table)

    def test_a_posterior_that_is_not_converged_is_named_in_the_file_and_on_the_screen(self):
        thin = self.mine / "regions" / "short"
        shutil.copytree(self.directory, thin)
        record = json.loads((thin / "posterior.json").read_text())
        name = record["searched"][0]
        record["convergence"] = {
            "converged": False,
            "draws_short": False,
            "shortfall": [{"name": name, "reason": "x", "kinds": ["ess"]}],
        }
        (thin / "posterior.json").write_text(json.dumps(record, indent=2) + "\n")
        status, out, err = self.predict("--draws", str(DRAWS), region=thin)
        self.assertEqual(status, 0, err)
        document = json.loads(self.written(thin)[0].read_text())
        self.assertEqual(
            document["convergence"], {"converged": False, "short": [name], "draws_short": False}
        )
        self.assertRegex(out, rf"not converged.*{name}")
        table = self.written(thin)[0].with_suffix(".md").read_text()
        self.assertRegex(table, rf"Posterior: not converged, short coordinates {name}\.")
        self.assertNotIn("settled", out + table)

    def test_a_posterior_that_is_only_unsettled_names_the_settling_shortfall(self):
        """Every coordinate on target and the draws enough, the retained chain not settled: the
        file records the settling block, and the screen and the table give that as the reason."""
        unsettled = self.mine / "regions" / "unsettled"
        shutil.copytree(self.directory, unsettled)
        record = json.loads((unsettled / "posterior.json").read_text())
        settled = {"last_change_step": 4000, "taus": 3.2, "required_taus": 5, "met": False}
        record["convergence"].update(
            {"converged": False, "draws_short": False, "shortfall": [], "settled": settled}
        )
        (unsettled / "posterior.json").write_text(json.dumps(record, indent=2) + "\n")
        status, out, err = self.predict("--draws", str(DRAWS), region=unsettled)
        self.assertEqual(status, 0, err)
        document = json.loads(self.written(unsettled)[0].read_text())
        self.assertEqual(
            document["convergence"],
            {"converged": False, "short": [], "draws_short": False, "settled": settled},
        )
        reason = (
            "the retained chain is not settled: its retained steps begin 3.2 tau after the last "
            "reset or step-size update, below 5"
        )
        self.assertIn(f"posterior not converged: {reason}; the band is only", out)
        table = self.written(unsettled)[0].with_suffix(".md").read_text()
        self.assertIn(f"Posterior: not converged, {reason}.", table)
        self.assertNotIn("too few draws", out + table)

    def test_unsupported_columns_are_listed_with_the_emulator_s_reason_and_not_predicted(self):
        status, out, err = self.predict("--draws", str(DRAWS))
        self.assertEqual(status, 0, err)
        document = self.document()
        reasons = {
            (u.column.statistic, u.column.label): u.reason
            for u in load_emulator(self.mine, self.emulator).unsupported
        }
        self.assertTrue(reasons)
        listed = {(u["statistic"], u["label"]): u["reason"] for u in document["unsupported"]}
        self.assertEqual(listed, reasons)
        predicted = {(c["statistic"], c["label"]) for c in document["columns"]}
        self.assertFalse(predicted & set(listed))

    def test_a_named_statistic_limits_the_band(self):
        status, _, err = self.predict("--draws", str(DRAWS), "--statistic", "smf_z0")
        self.assertEqual(status, 0, err)
        self.assertEqual(self.document()["statistics"], ["smf_z0"])
        self.assertEqual({c["statistic"] for c in self.document()["columns"]}, {"smf_z0"})

    def test_a_statistic_without_a_supported_column_is_listed_and_hashed_apart(self):
        """sfrd's columns are made unsupported: a default run, ``--statistic smf_z0`` and
        ``--statistic sfrd`` write three files; sfrd's has no bands and lists its columns with
        the emulator's reason; confirming it is refused."""
        real = load_emulator(self.mine, self.emulator)
        kept = tuple(m for m in real.models if m.column.statistic != "sfrd")
        dropped = tuple(
            Unsupported(m.column, "sparse", 0.0)
            for m in real.models
            if m.column.statistic == "sfrd"
        )
        emulator = dataclasses.replace(real, models=kept, unsupported=(*real.unsupported, *dropped))
        with mock.patch.object(predict_module, "load_emulator", return_value=emulator):
            for options in ([], ["--statistic", "smf_z0"], ["--statistic", "sfrd"]):
                self.assertEqual(self.predict("--draws", str(DRAWS), *options)[0], 0)
            status, _, err = self.predict("--statistic", "sfrd", "--confirm", "2")
            self.assertEqual(status, 1, err)
            self.assertIn("--confirm", err)
        documents = {
            tuple(d["statistics"]): d for d in map(json.loads, map(Path.read_text, self.written()))
        }
        self.assertEqual(len(self.written()), 3)
        only = documents[("sfrd",)]
        self.assertEqual(only["columns"], [])
        self.assertEqual({u["statistic"] for u in only["unsupported"]}, {"sfrd"})
        self.assertEqual({u["reason"] for u in only["unsupported"]}, {"sparse"})
        self.assertEqual(
            {c["statistic"] for c in documents[("smf_z0", "sfrd")]["columns"]}, {"smf_z0"}
        )

    def test_one_seed_gives_the_same_bytes_and_another_gives_another_file(self):
        self.assertEqual(self.predict("--draws", str(DRAWS))[0], 0)
        [first] = self.written()
        again = tmp_path(self) / "again"
        shutil.copytree(self.store, again)
        status, out, err = self.main(
            "--store",
            str(again),
            "predict",
            "--spec",
            str(self.spec_path),
            "--fit",
            str(self.fit_path),
            "--region",
            str(again / "regions" / self.region.name),
            "--draws",
            str(DRAWS),
        )
        self.assertEqual(status, 0, err)
        [second] = self.written(again / "regions" / self.region.name)
        self.assertEqual((first.name, first.read_bytes()), (second.name, second.read_bytes()))
        self.assertEqual(self.predict("--draws", str(DRAWS), "--seed", "1")[0], 0)
        self.assertEqual(len(self.written()), 2)

    def test_an_existing_file_of_equal_bytes_is_unchanged_and_of_other_content_refused(self):
        self.assertEqual(self.predict("--draws", str(DRAWS))[0], 0)
        [path] = self.written()
        data = path.read_bytes()
        status, out, _ = self.predict("--draws", str(DRAWS))
        self.assertEqual(status, 0)
        self.assertIn(f"unchanged (already written) {path}", out)
        self.assertEqual(path.read_bytes(), data)
        other = json.loads(data)
        other["draws"] += 1
        path.write_text(json.dumps(other, indent=2) + "\n")
        status, _, err = self.predict("--draws", str(DRAWS))
        self.assertEqual(status, 1, err)
        self.assertIn(str(path), err)
        self.assertEqual(json.loads(path.read_text()), other)

    def test_a_prediction_written_without_the_later_convergence_fields_is_unchanged(self):
        """A file whose ``convergence`` block lacks ``draws_short`` and ``settled``, as an earlier
        writer wrote it, is the same prediction: a rerun leaves it and its tables as they are."""
        self.assertEqual(self.predict("--draws", str(DRAWS))[0], 0)
        [path] = self.written()
        earlier = json.loads(path.read_text())
        earlier["convergence"] = {k: earlier["convergence"][k] for k in ("converged", "short")}
        data = (json.dumps(earlier, indent=2) + "\n").encode("utf-8")
        path.write_bytes(data)
        tables = path.with_suffix(".md")
        tables.write_bytes(tables.read_bytes() + b"as an earlier writer wrote it\n")
        tabled = tables.read_bytes()
        status, out, err = self.predict("--draws", str(DRAWS))
        self.assertEqual(status, 0, err)
        self.assertIn(f"unchanged (already written) {path}", out)
        self.assertEqual((path.read_bytes(), tables.read_bytes()), (data, tabled))

    def test_a_current_prediction_reformatted_with_other_tables_is_refused(self):
        """A file that holds the later convergence fields is compared byte for byte, its tables
        included: the same content reformatted, beside altered tables, is refused."""
        self.assertEqual(self.predict("--draws", str(DRAWS))[0], 0)
        [path] = self.written()
        path.write_text(json.dumps(json.loads(path.read_text()), indent=4) + "\n")
        tables = path.with_suffix(".md")
        tables.write_bytes(tables.read_bytes() + b"altered\n")
        status, _, err = self.predict("--draws", str(DRAWS))
        self.assertEqual(status, 1, err)
        self.assertIn("already holds other content", err)

    def test_a_thinned_posterior_is_read_as_stored(self):
        """The copy keeps every second step and records ``stored_thinning`` 2: its stored rows are
        the draws available (more is refused), and the output records the thinning."""
        thin = self.mine / "regions" / "thin"
        shutil.copytree(self.directory, thin)
        chain = np.load(thin / "posterior-draws.npz")["chain"][::2]
        np.savez(thin / "posterior-draws.npz", chain=chain)
        record = json.loads((thin / "posterior.json").read_text())
        record["npz"]["sha256"] = sha256_bytes((thin / "posterior-draws.npz").read_bytes())
        record["convergence"]["stored_thinning"] = 2
        (thin / "posterior.json").write_text(json.dumps(record, indent=2) + "\n")
        rows = chain.shape[0] * chain.shape[1]
        err = self.refused("--draws", str(rows + 1), region=thin)
        self.assertIn("--draws", err)
        status, _, err = self.predict("--draws", str(rows), region=thin)
        self.assertEqual(status, 0, err)
        self.assertEqual(json.loads(self.written(thin)[0].read_text())["stored_thinning"], 2)


class TestRefusals(PredictCase):
    """Each refusal is a ``PredictError`` (exit 1 on the command line) naming the input at fault,
    and writes and runs nothing."""

    def test_each_names_its_input(self):
        outside = tmp_path(self) / "elsewhere"
        shutil.copytree(self.directory, outside)
        cases = {  # name: (command arguments, region, fit, what the message names)
            "confirm above draws": ({"draws": 5, "confirm": 6}, None, None, "--confirm"),
            "draws above the stored rows": ({"draws": 100000}, None, None, "--draws"),
            "unknown statistic": ({"statistics": ["no_such"]}, None, None, "--statistic"),
            "region outside the store": ({}, outside, None, "--region"),
            "region of another fit": ({}, None, self.other_fit_path, "fit_definition.identity"),
        }
        flags = {"draws": "--draws", "confirm": "--confirm", "statistics": "--statistic"}
        for name, (arguments, region, fit, named) in cases.items():
            with self.subTest(name):
                options = [
                    o
                    for key, value in arguments.items()
                    for v in (value if isinstance(value, list) else [value])
                    for o in (flags[key], str(v))
                ]
                self.assertIn(named, self.refused(*options, region=region, fit=fit))
                with mock.patch.dict(os.environ, {STORE_ENV: str(self.mine)}):
                    with self.assertRaisesRegex(PredictError, re.escape(named)):
                        predict_module.predict_command(
                            self.spec_path,
                            self.root,
                            fit or self.fit_path,
                            region or self.directory,
                            **{"draws": DRAWS, **arguments},
                        )

    def test_a_stale_emulator(self):
        real = region_module.training_data

        def stale(*args, **keywords):
            return dataclasses.replace(real(*args, **keywords), identity="2" * 64)

        with mock.patch.object(region_module, "training_data", side_effect=stale):
            err = self.refused("--draws", str(DRAWS))
        self.assertIn(f"emulator {self.emulator}", err)

    def test_an_emulator_whose_free_inputs_are_not_the_posterior_s_coordinates(self):
        record = json.loads((self.directory / "posterior.json").read_text())
        record["conditioned"] = {}
        (self.directory / "posterior.json").write_text(json.dumps(record, indent=2) + "\n")
        err = self.refused("--draws", str(DRAWS))
        self.assertIn("u_SubSteps", err)


class TestConfirm(PredictCase):
    """``--confirm``: real runs at the first draws, the proposed set, the counts and the guards."""

    def confirmed(self, seed=None, *options):
        seed = self.colliding_seed() if seed is None else seed
        return self.predict(
            "--draws", str(DRAWS), "--confirm", str(CONFIRM), "--seed", str(seed), *options
        )

    def counts(self, out: str) -> tuple:
        [line] = re.findall(
            r"^confirm: (\d+) rows requested, (\d+) unique run keys, (\d+) runs started;", out, re.M
        )
        return tuple(int(n) for n in line)

    def test_two_draws_of_one_run_key_are_counted_apart_and_a_second_call_starts_none(self):
        before = (self.stored_sets(), self.runs_logged())
        status, out, err = self.confirmed()
        self.assertEqual(status, 0, err)
        self.assertEqual(self.counts(out), (CONFIRM, CONFIRM - 1, CONFIRM - 1))
        self.assertEqual(self.runs_logged(), before[1] + CONFIRM - 1)
        stored = set(self.stored_sets()) - set(before[0])
        [name] = sorted(n for n in stored if n.endswith(".csv"))
        self.assertRegex(name, r"^pr-[0-9a-f]{12}\.csv$")
        self.assertEqual(stored, {name, name.replace(".csv", ".json")})
        document = self.document()["confirm"]
        self.assertEqual(
            (document["rows"], document["unique_runs"], len(document["runs"])),
            (CONFIRM, CONFIRM - 1, CONFIRM),
        )
        text = self.written()[0].read_text()
        self.assertNotIn("started", text)
        self.assertIn("interval unreliable", out)  # nine runs, under the twenty a rate needs
        self.assertIn("interval unreliable", self.written()[0].with_suffix(".md").read_text())
        self.assertEqual(document["set"], name.removesuffix(".csv"))
        self.assertEqual((self.designs / name).read_text().count("\n"), CONFIRM + 1)
        self.check_hand_worked_interval(document)
        data = self.written()[0].read_bytes()
        status, out, err = self.confirmed()
        self.assertEqual(status, 0, err)
        self.assertEqual(self.counts(out), (CONFIRM, CONFIRM - 1, 0))
        self.assertEqual(self.runs_logged(), before[1] + CONFIRM - 1)
        self.assertEqual(self.written()[0].read_bytes(), data)

    def check_hand_worked_interval(self, document):
        """Each statistic's rate and interval equal the hand computation over its run clusters
        (two rows of one run key are one cluster), and differ from one cluster per row."""
        for rates in document["statistics"]:
            mine = [p for p in document["pairs"] if p["statistic"] == rates["statistic"]]
            clusters = {}
            for pair in mine:
                c, n = clusters.get(pair["run"], (0, 0))
                clusters[pair["run"]] = (c + pair["inside"], n + 1)
            total = sum(n for _, n in clusters.values())
            p = sum(c for c, _ in clusters.values()) / total
            self.assertEqual(
                (rates["inside"]["pairs"], rates["inside"]["runs"]), (total, len(clusters))
            )
            self.assertAlmostEqual(rates["inside"]["observed"], p)
            R = len(clusters)
            variance = R / (R - 1) * sum((c - p * n) ** 2 for c, n in clusters.values()) / total**2
            half = 1.96 * math.sqrt(variance)
            expected = [max(0.0, p - half), min(1.0, p + half)]
            np.testing.assert_allclose(rates["inside"]["interval"], expected, atol=1e-12)
        self.assertLess(len({p["run"] for p in document["pairs"]}), len(document["runs"]))

    def test_a_rebuilt_executable_stops_the_confirmation_before_any_run(self):
        executable = self.root / "mimic"
        original = executable.read_text()
        self.addCleanup(executable.write_text, original)
        member = hashlib.sha256((original + "# rebuilt\n").encode()).hexdigest()
        write_lineage(
            self.mine,
            Lineage(
                (
                    *read_lineage(self.mine).members,
                    {"sha256": member, "role": "adopted", "utc": "t"},
                )
            ),
        )
        real = predict_module.run_round

        def rebuilt_then_run(*arguments, **keywords):
            rebuild_fake_mimic(self.root, "rebuilt")
            return real(*arguments, **keywords)

        before = (self.stored_sets(), self.runs_stored(), self.runs_logged())
        with mock.patch.object(predict_module, "run_round", rebuilt_then_run):
            status, _, err = self.confirmed(0)
        self.assertEqual(status, 2, err)
        self.assertIn("binary_sha256", err)
        self.assertEqual((self.stored_sets(), self.runs_stored(), self.runs_logged()), before)
        self.assertEqual(self.written(), [])

    def test_a_changed_run_time_input_stops_the_confirmation_before_any_run(self):
        info = self.root / "simulations" / self.spec.simulation / "simulation_info.yaml"
        original = info.read_text()
        self.assertIn("omega_matter: 0.25", original)
        self.addCleanup(info.write_text, original)
        real = predict_module.run_round

        def edited_then_run(*arguments, **keywords):
            info.write_text(original.replace("omega_matter: 0.25", "omega_matter: 0.26"))
            return real(*arguments, **keywords)

        before = (self.stored_sets(), self.runs_stored(), self.runs_logged())
        with mock.patch.object(predict_module, "run_round", edited_then_run):
            status, _, err = self.confirmed(0)
        self.assertEqual(status, 2, err)
        self.assertIn("simulation_info", err)
        self.assertEqual((self.stored_sets(), self.runs_stored(), self.runs_logged()), before)
        self.assertEqual(self.written(), [])

    def test_inputs_changed_after_the_fit_refuse_every_command_that_would_start_runs(self):
        """The emulator was trained on runs made under the tree files as they were: once one is
        replaced, ``predict --confirm`` and ``benchmark`` are refused naming the emulator and
        start no run; with the inputs as they were, both proceed."""
        info = yaml.safe_load(
            (self.root / "simulations" / self.spec.simulation / "simulation_info.yaml").read_text()
        )["input"]
        directory, names = tree_files(self.root, {**info, "first_file": 0, "last_file": 3})
        tree = directory / names[0]
        original = tree.read_bytes()
        self.addCleanup(tree.write_bytes, original)
        spec = ["--spec", str(self.spec_path), "--fit", str(self.fit_path)]
        commands = {
            "predict": lambda: self.confirmed(0),
            "benchmark": lambda: self.main(
                "--store",
                str(self.mine),
                "benchmark",
                *spec,
                "--emulator",
                self.emulator,
                "--region",
                str(self.directory),
                "--size",
                "2",
                "--generations",
                "1",
                "--starts",
                "1",
                "--polish-max-iterations",
                "1",
                "--workers",
                "4",
            ),
        }
        for name, command in commands.items():
            with self.subTest(command=name, inputs="changed"):
                tree.write_bytes(original + b"\0")
                before = (
                    self.stored_sets(),
                    self.runs_stored(),
                    self.runs_logged(),
                    self.written(),
                )
                status, _, err = command()
                self.assertEqual(status, 1, err)
                self.assertIn(self.emulator, err)
                after = (self.stored_sets(), self.runs_stored(), self.runs_logged(), self.written())
                self.assertEqual(after, before)
            with self.subTest(command=name, inputs="unchanged"):
                tree.write_bytes(original)
                status, _, err = command()
                self.assertEqual(status, 0, err)

    def test_a_failed_run_stops_the_confirmation_and_writes_nothing(self):
        mode = self.root / FAKE_MIMIC_MODE
        mode.write_text("exit1")
        self.addCleanup(mode.unlink)
        status, _, err = self.confirmed(0)
        self.assertEqual(status, 2, err)
        self.assertIn("failed", err)
        self.assertEqual(self.written(), [])


if __name__ == "__main__":
    unittest.main()
