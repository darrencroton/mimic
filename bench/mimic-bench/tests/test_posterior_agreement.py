"""The posterior agreement rule (:mod:`mimic_bench.posterior_agreement`) and ``posterior-agree``.

* On hand-built records and chains: two converged posteriors with the same draws pass in mode
  ``converged``; a chain-length shortfall alone passes in mode ``agreement``; the quantile
  tolerance passes just inside 0.02 and fails just beyond it, naming the coordinate and quantile;
  each other unmet condition (an R-hat or ESS beyond the posterior's own recorded bound, a window
  not found, an unavailable R-hat, the minimum draws not reached, a shortfall of another kind)
  fails on either side, naming it; a pair of two calibrations or of one region seed is refused,
  naming the field; a stored chain that is not the recorded retained chain is refused.
* ``posterior-agree`` on the planted control of ``test_plant`` (its P1 region, a copy recorded at
  another region seed and its real unconverged second region): it prints the verdict line and the
  record, writes nothing, and refuses other than two regions.
"""

import copy
import json
import math
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_plant  # noqa: E402
from common import class_tmp_path  # noqa: E402
from mimic_bench.posterior import DEFAULT_ESS, RHAT_MAX  # noqa: E402
from mimic_bench.posterior_agreement import (  # noqa: E402
    AGREEMENT,
    AGREEMENT_QUANTILES,
    AGREEMENT_RULE,
    AGREEMENT_TOLERANCE,
    CONVERGED,
    SHARED,
    PosteriorAgreementError,
    PosteriorDraws,
    posterior_agreement,
    verdict_line,
)

SAMPLED = ["a", "b", "inert"]
STEPS, WALKERS = 400, 8


def document(seed=1, posterior_seed=0, ess_target=1000, rhat_max=1.1, retained=STEPS, thinning=1):
    """A converged posterior's record (format 3), with the fields the rule reads."""
    return {
        "format_version": 3,
        "spec": {"sha256": "1" * 64},
        "fit_definition": {"identity": "2" * 64},
        "emulator": "3" * 64,
        "training": {"identity": "4" * 64, "sets": ["design"]},
        "reducer_set_identity": "5" * 64,
        "sampled": list(SAMPLED),
        "region_settings": {"n": 256, "seed": seed, "substeps": 10, "inert": 0.5},
        "settings": {
            "walkers": WALKERS,
            "ess_target": ess_target,
            "min_draws": 1000,
            "rhat_max": rhat_max,
            "posterior_seed": posterior_seed,
        },
        "convergence": {
            "estimator": "tau: ...",
            "retained_steps": retained,
            "stored_thinning": thinning,
            "converged": True,
            "draws_short": False,
            "parameters": [
                {"name": name, "window_found": True, "ess": 2000.0, "rhat": 1.01}
                for name in SAMPLED
            ],
            "shortfall": [],
        },
    }


def chain(seed=0):
    """Uniform draws of the three sampled coordinates, shape (steps, walkers, 3)."""
    return np.random.default_rng(seed).random((STEPS, WALKERS, len(SAMPLED)))


def short(record, name="a", kinds=("chain_length",)):
    """``record`` recorded as unconverged with a shortfall of ``kinds`` in ``name``."""
    record["convergence"]["converged"] = False
    record["convergence"]["shortfall"].append(
        {"name": name, "reason": "as recorded", "kinds": list(kinds)}
    )
    return record


def pair(primary=None, independent=None, draws=None, other_draws=None):
    """The primary (region seed 1, posterior seed 0) and the independent posterior (region seed 2,
    posterior seed 4), by default converged with the same draws."""
    draws = chain() if draws is None else draws
    return (
        PosteriorDraws("primary/posterior.json", primary or document(1), draws),
        PosteriorDraws(
            "independent/posterior.json",
            independent or document(2, 4),
            draws.copy() if other_draws is None else other_draws,
        ),
    )


class TestRule(unittest.TestCase):
    """The rule on hand-built records and chains."""

    def test_the_tolerance_quantiles_and_shared_fields_are_the_stated_constants(self):
        self.assertEqual(AGREEMENT_TOLERANCE, 0.02)
        self.assertEqual(AGREEMENT_QUANTILES, (0.05, 0.50, 0.95))
        self.assertEqual(
            tuple(key for key, _ in SHARED),
            (
                "spec.sha256",
                "fit_definition.identity",
                "emulator",
                "training.identity",
                "reducer_set_identity",
                "sampled",
                "region_settings.n",
                "region_settings.substeps",
                "region_settings.inert",
            ),
        )

    def test_known_good_two_converged_posteriors_of_the_same_draws_pass_in_converged_mode(self):
        draws = chain()
        record = posterior_agreement(*pair(draws=draws))
        self.assertEqual(
            (record["pass"], record["mode"], record["tolerance"], record["rule"]),
            (True, CONVERGED, 0.02, AGREEMENT_RULE),
        )
        self.assertEqual(record["quantiles"], [0.05, 0.5, 0.95])
        self.assertEqual(record["largest_difference"]["value"], 0.0)
        expected = np.quantile(draws.reshape(-1, 3), [0.05, 0.5, 0.95], axis=0)
        self.assertEqual([entry["name"] for entry in record["coordinates"]], SAMPLED)
        for d, entry in enumerate(record["coordinates"]):
            np.testing.assert_allclose(entry["primary"], expected[:, d], rtol=0, atol=1e-15)
            np.testing.assert_allclose(entry["independent"], expected[:, d], rtol=0, atol=1e-15)
        self.assertEqual(
            {
                role: (side["region_seed"], side["posterior_seed"], side["min_draws"])
                for role, side in record["posteriors"].items()
            },
            {"primary": (1, 0, 1000), "independent": (2, 4, 1000)},
        )
        json.dumps(record, allow_nan=False)  # a JSON record as written

    def test_known_good_a_chain_length_shortfall_alone_passes_in_agreement_mode(self):
        for side in ("primary", "independent", "both"):
            with self.subTest(side=side):
                primary = short(document(1)) if side in ("primary", "both") else None
                independent = short(document(2), "b") if side in ("independent", "both") else None
                record = posterior_agreement(*pair(primary, independent))
                self.assertEqual((record["pass"], record["mode"]), (True, AGREEMENT))
                for judged in record["posteriors"].values():
                    self.assertEqual((judged["unmet"], judged["rules_met"]), ([], True))
        record = posterior_agreement(*pair(short(document(1))))
        self.assertEqual(
            record["posteriors"]["primary"]["shortfall"],
            [{"name": "a", "kinds": ["chain_length"], "reason": "as recorded"}],
        )

    def test_the_quantile_difference_passes_just_inside_the_tolerance_and_fails_beyond_it(self):
        draws = chain()
        for side, shift, passed in (
            ("independent", 0.0195, True),
            ("independent", 0.0205, False),
            ("independent", -0.0195, True),
            ("independent", -0.0205, False),
            ("primary", 0.0205, False),
        ):
            with self.subTest(side=side, shift=shift):
                moved = draws.copy()
                moved[:, :, 1] += shift
                if side == "independent":
                    record = posterior_agreement(*pair(draws=draws, other_draws=moved))
                else:
                    record = posterior_agreement(*pair(draws=moved, other_draws=draws.copy()))
                largest = record["largest_difference"]
                self.assertEqual(record["pass"], passed)
                self.assertAlmostEqual(largest["value"], abs(shift), delta=1e-12)
                self.assertEqual(largest["coordinate"], "b")
        other = draws.copy()
        median = np.median(draws[:, :, 2])
        upper = other[:, :, 2] > median
        other[:, :, 2][upper] = median + 1.1 * (other[:, :, 2][upper] - median)
        record = posterior_agreement(*pair(draws=draws, other_draws=other))
        largest = record["largest_difference"]
        expected = 0.1 * (np.quantile(draws[:, :, 2], 0.95) - median)
        self.assertEqual((largest["coordinate"], largest["quantile"]), ("inert", 0.95))
        self.assertAlmostEqual(largest["value"], expected, delta=1e-9)
        self.assertFalse(record["pass"])

    def test_known_bad_each_other_unmet_condition_fails_naming_it(self):
        def entry(record, name="a"):
            return next(e for e in record["convergence"]["parameters"] if e["name"] == name)

        def rhat(value, bound=1.1):
            def change(record):
                record["settings"]["rhat_max"] = bound
                entry(record)["rhat"] = value

            return change

        def ess(value, target=1000):
            def change(record):
                record["settings"]["ess_target"] = target
                entry(record)["ess"] = value

            return change

        def window(record):  # its ESS is below the target too: not judged without the window
            entry(record)["window_found"] = False
            entry(record)["ess"] = 900.0

        def draws_short(record):
            record["convergence"]["draws_short"] = True

        def other_kind(record):
            short(record, "b", ("chain_length", "rhat"))

        def beside_its_figure(record):  # as the sampler records it: the figure and its kind
            entry(record)["rhat"] = 1.2
            short(record, "a", ("rhat",))

        cases = (
            ("rhat above the default", rhat(1.12), "a: split R-hat 1.1200 above 1.1"),
            ("rhat above the recorded bound", rhat(1.08, 1.05), "a: split R-hat 1.0800 above 1.05"),
            ("rhat unavailable", rhat(None), "a: split R-hat unavailable"),
            ("ESS below the default", ess(900.0), "a: ESS 900 below 1000"),
            ("ESS below the recorded target", ess(1500.0, 2000), "a: ESS 1500 below 2000"),
            ("window not found", window, "a: window not found"),
            ("draws short", draws_short, "the retained draws are below the minimum"),
            ("another shortfall kind", other_kind, "b: shortfall rhat"),
            ("a kind beside its figure", beside_its_figure, "a: split R-hat 1.2000 above 1.1"),
        )
        self.assertEqual((RHAT_MAX, DEFAULT_ESS), (1.1, 1000))  # the module bounds, not judged
        for name, change, unmet in cases:
            for role in ("primary", "independent"):
                with self.subTest(case=name, role=role):
                    records = {"primary": document(1), "independent": document(2, 4)}
                    change(records[role])
                    record = posterior_agreement(*pair(records["primary"], records["independent"]))
                    self.assertFalse(record["pass"])
                    self.assertEqual(record["largest_difference"]["value"], 0.0)
                    judged = record["posteriors"][role]
                    self.assertEqual(judged["unmet"], [unmet])  # listed once
                    self.assertFalse(judged["rules_met"])
                    other = "independent" if role == "primary" else "primary"
                    self.assertEqual(record["posteriors"][other]["unmet"], [])

    def test_the_unmet_conditions_are_listed_in_order(self):
        record = document(2, 4)
        b, inert = record["convergence"]["parameters"][1:]
        inert["rhat"], b["window_found"], b["rhat"] = 1.2, False, None
        record["convergence"]["draws_short"] = True
        short(record, "a", ("chain_length", "ess"))
        judged = posterior_agreement(*pair(independent=record))["posteriors"]["independent"]
        self.assertEqual(
            judged["unmet"],
            [
                "b: window not found",
                "b: split R-hat unavailable",
                "inert: split R-hat 1.2000 above 1.1",
                "the retained draws are below the minimum",
                "a: shortfall ess",
            ],
        )

    def test_known_bad_a_pair_of_two_calibrations_or_one_region_seed_is_refused(self):
        def changed(key):
            record = document(2, 4)
            *path, last = key.split(".")
            holder = record
            for part in path:
                holder = holder[part]
            holder[last] = ["x", "y", "z"] if last == "sampled" else 7
            return record

        for key, _ in SHARED:
            with self.subTest(key=key):
                with self.assertRaises(PosteriorAgreementError) as caught:
                    posterior_agreement(*pair(independent=changed(key)))
                self.assertIn(f"independent/posterior.json: {key} ", str(caught.exception))
        with self.assertRaises(PosteriorAgreementError) as caught:
            posterior_agreement(*pair(independent=document(1)))
        self.assertIn("independent/posterior.json: region_settings.seed 1", str(caught.exception))

        class Refused(ValueError):
            pass

        with self.assertRaises(Refused):
            posterior_agreement(*pair(independent=document(1)), Refused)

    def test_known_bad_a_record_or_stored_chain_the_rule_cannot_read_is_refused(self):
        def drop(*path):
            def change(record):
                holder = record
                for part in path[:-1]:
                    holder = holder[part]
                del holder[path[-1]]

            return change

        def put(value, *path):
            def change(record):
                holder = record
                for part in path[:-1]:
                    holder = holder[part]
                holder[path[-1]] = value

            return change

        def format_2(record):  # a format-2 record of a writer without the stored thinning
            record["format_version"] = 2
            del record["convergence"]["stored_thinning"]

        entry = ("convergence", "parameters", 0)
        cases = (
            ("no estimator", drop("convergence", "estimator"), None, "no convergence estimator"),
            ("other coordinates", put("z", *entry, "name"), None, "not the sampled coordinates"),
            ("no ESS target", drop("settings", "ess_target"), None, "settings.ess_target: no such"),
            (
                "a boolean ESS target",
                put(True, "settings", "ess_target"),
                None,
                "settings.ess_target: True is not a finite number",
            ),
            (
                "a boolean R-hat bound",
                put(False, "settings", "rhat_max"),
                None,
                "settings.rhat_max: False is not a finite number",
            ),
            (
                "a non-finite bound",
                put(math.inf, "settings", "rhat_max"),
                None,
                "settings.rhat_max: inf",
            ),
            (
                "an entry without its ESS",
                drop(*entry, "ess"),
                None,
                "convergence.parameters[0].ess: no such field",
            ),
            (
                "a boolean ESS",
                put(True, *entry, "ess"),
                None,
                "convergence.parameters[0].ess: True is not a finite number",
            ),
            (
                "a window flag that is not a flag",
                put(1, *entry, "window_found"),
                None,
                "convergence.parameters[0].window_found: 1 is not true or false",
            ),
            (
                "a shortfall without its kinds",
                put([{"name": "a", "reason": "r"}], "convergence", "shortfall"),
                None,
                "convergence.shortfall[0].kinds: no such field",
            ),
            (
                "draws_short null",
                put(None, "convergence", "draws_short"),
                None,
                "convergence.draws_short: None is not true or false",
            ),
            (
                "draws_short missing",
                drop("convergence", "draws_short"),
                None,
                "convergence.draws_short: no such field",
            ),
            (
                "a thinning of 0",
                put(0, "convergence", "stored_thinning"),
                None,
                "convergence.stored_thinning: 0 is not a positive integer",
            ),
            (
                "retained steps as text",
                put("400", "convergence", "retained_steps"),
                None,
                "convergence.retained_steps: '400' is not a positive integer",
            ),
            (
                "a format-2 record without a field",
                format_2,
                None,
                "convergence.stored_thinning: no such field",
            ),
            (
                "another thinning",
                put(3, "convergence", "stored_thinning"),
                None,
                "not (134, 8, 3) (134 steps: the 400 retained, every 3; settings.walkers 8; "
                "3 sampled coordinates)",
            ),
            ("burned again", None, chain()[STEPS // 2 :], "shape (200, 8, 3), not (400, 8, 3)"),
            ("another walker count", None, chain()[:, :6], "shape (400, 6, 3), not (400, 8, 3)"),
            (
                "another coordinate count",
                None,
                chain()[:, :, :2],
                "shape (400, 8, 2), not (400, 8, 3)",
            ),
        )
        for name, change, draws, refused in cases:
            with self.subTest(case=name):
                record = document(2, 4)
                if change is not None:
                    change(record)
                with self.assertRaises(PosteriorAgreementError) as caught:
                    posterior_agreement(*pair(independent=record, other_draws=draws))
                self.assertIn(
                    f"independent/posterior.json: {'' if draws is None else 'a '}",
                    str(caught.exception),
                )
                self.assertIn(refused, str(caught.exception))
        draws = chain()
        draws[3, 2, 1] = np.nan
        with self.assertRaises(PosteriorAgreementError) as caught:
            posterior_agreement(*pair(other_draws=draws))
        self.assertIn("non-finite", str(caught.exception))

    def test_the_verdict_line_states_the_verdict_mode_difference_and_shortfalls(self):
        passed = posterior_agreement(*pair(short(document(1))))
        self.assertEqual(
            verdict_line(passed),
            "PASS (mode agreement; largest quantile difference 0.0000 (a, 0.05 quantile), "
            "tolerance 0.02; primary: short a chain_length; independent: converged)",
        )
        primary, independent = document(1), document(2, 4)
        independent["convergence"]["parameters"][1]["rhat"] = 1.3
        line = verdict_line(posterior_agreement(*pair(primary, independent)))
        self.assertTrue(line.startswith("FAIL (mode converged;"), line)
        self.assertTrue(line.endswith("; independent unmet: b: split R-hat 1.3000 above 1.1)"))
        primary["convergence"]["parameters"][0]["ess"] = 10.0
        short(independent, "inert")
        self.assertEqual(
            verdict_line(posterior_agreement(*pair(primary, independent))),
            "FAIL (mode agreement; largest quantile difference 0.0000 (a, 0.05 quantile), "
            "tolerance 0.02; primary: converged; primary unmet: a: ESS 10 below 1000; "
            "independent: short inert chain_length; "
            "independent unmet: b: split R-hat 1.3000 above 1.1)",
        )

    def test_the_inputs_are_not_changed(self):
        primary, independent = pair(short(document(1)))
        before = copy.deepcopy((primary.document, independent.document))
        draws = (primary.chain.copy(), independent.chain.copy())
        posterior_agreement(primary, independent)
        self.assertEqual((primary.document, independent.document), before)
        np.testing.assert_array_equal(primary.chain, draws[0])
        np.testing.assert_array_equal(independent.chain, draws[1])


class TestCommand(test_plant.ScoreCase):
    """``posterior-agree`` on the planted control's P1 region, a copy of it recorded at region
    seed 5 and the control's second region (seed 3, 60 steps, unconverged)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.twin = test_plant.twin_region(cls.region, class_tmp_path(cls) / "seed-5", 5)

    def agree(self, *regions):
        arguments = [item for region in regions for item in ("--region", str(region))]
        before = test_plant.files_under(self.base / "store", *regions)
        status, out, err = test_plant.invoke(
            self.root,
            "posterior-agree",
            "--spec",
            str(self.spec),
            "--fit",
            str(self.fit),
            *arguments,
        )
        self.assertEqual(test_plant.files_under(self.base / "store", *regions), before)
        return status, out, err

    def test_known_good_it_prints_the_verdict_then_the_record_and_writes_nothing(self):
        status, out, err = self.agree(self.region, self.twin)
        self.assertEqual(status, 0, err)
        line, _, rest = out.partition("\n")
        self.assertTrue(line.startswith("posterior-agree: PASS (mode converged;"), line)
        record = json.loads(rest)
        self.assertEqual((record["pass"], record["largest_difference"]["value"]), (True, 0.0))
        self.assertEqual(
            record["posteriors"]["independent"]["file"], str(self.twin / "posterior.json")
        )

    def test_known_bad_an_unconverged_independent_posterior_fails_with_exit_0(self):
        status, out, err = self.agree(self.region, self.other_region)
        self.assertEqual(status, 0, err)
        self.assertTrue(out.startswith("posterior-agree: FAIL ("), out)
        record = json.loads(out.partition("\n")[2])
        self.assertTrue(record["posteriors"]["independent"]["unmet"])
        self.assertGreater(record["largest_difference"]["value"], 0)  # its own draws are compared

    def test_known_bad_other_than_two_regions_or_one_region_twice_is_refused(self):
        for regions, refused in (
            ((self.region,), "--region given 1 time(s), not twice"),
            ((self.region, self.twin, self.other_region), "--region given 3 time(s), not twice"),
            ((self.region, self.region), "region_settings.seed 1, the primary's"),
        ):
            with self.subTest(regions=len(regions), refused=refused):
                status, out, err = self.agree(*regions)
                self.assertEqual((status, out), (1, ""), err)
                self.assertIn(refused, err)


if __name__ == "__main__":
    unittest.main()
