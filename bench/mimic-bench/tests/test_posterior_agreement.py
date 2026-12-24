"""The posterior agreement rule (:mod:`mimic_bench.posterior_agreement`) and ``posterior-agree``.

* The quantile verdict at its boundaries (table-driven), the combined verdict, and the resolution:
  the indicator's ESS of independent draws near their count, the order-statistic interval of a
  uniform at its closed form, and an infinite resolution where the indicator's ``tau`` is not
  settled.
* On hand-built records and chains of independent draws (each record internally consistent: its
  retained draws, stored every 50th step, reach its minimum): a known-good pair passes, every
  searched coordinate agreeing and the inert coordinate reported against the uniform, not gated;
  the known-bad pair, one coordinate shifted by 0.03 (about two of its tolerance), fails, naming
  it; a near-uniform coordinate whose draws cannot resolve 0.02 is not tested, never a pass; two
  draws of one balanced bimodal posterior with a thin bridge, whose medians fall in either mode,
  are not tested, never disagree; and the known limit: two unconverged chains that disagree only
  below their 5% quantile pass.
* Two chains of the sampler at two seeds on a correlated Gaussian (correlated draws): every
  quantile agrees or is not tested.
* The rules: a chain-length shortfall alone passes in mode ``agreement``; each other unmet
  condition (an R-hat or ESS beyond the recorded bound, a window not found, an unavailable R-hat, a
  chain shorter than 20 tau, the minimum draws, an unsettled chain, a shortfall of another kind)
  fails, naming it; a pair of two calibrations, of one region or posterior seed, of other judging
  settings or of settings below the bench's defaults is refused, naming the field; a stored chain
  that is not the recorded retained chain is refused.
* ``posterior-agree`` on the planted control of ``test_plant`` (its P1 region, a copy recorded at
  another region seed and its real unconverged second region), each record raised in memory to what
  the rule judges (:func:`test_plant.judgeable`): it prints the verdict line and the record, writes
  nothing, and refuses other than two regions.
"""

import copy
import json
import math
import os
import sys
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.posterior_agreement as agreement_module  # noqa: E402
import test_plant  # noqa: E402
from common import class_tmp_path  # noqa: E402
from mimic_bench.posterior import SamplerSettings, ensemble_sampler  # noqa: E402
from mimic_bench.posterior_agreement import (  # noqa: E402
    AGREE,
    AGREEMENT,
    AGREEMENT_QUANTILES,
    AGREEMENT_RULE,
    AGREEMENT_TOLERANCE,
    CONVERGED,
    DISAGREE,
    DISTINCT,
    FAIL,
    FORMAT_VERSION,
    MIN_AGREEMENT_TAUS,
    NOT_TESTED,
    PASS,
    RESOLUTION_ERRORS,
    SETTINGS,
    SHARED,
    WIDTH_FRACTION,
    PosteriorAgreementError,
    PosteriorDraws,
    combined_verdict,
    posterior_agreement,
    quantile_resolution,
    quantile_verdict,
    verdict_line,
)

SAMPLED = ["a", "b", "inert"]
STEPS, WALKERS, THINNING = 500, 8, 50
DRAWS = STEPS * WALKERS
SD = 0.05


def document(seed=1, posterior_seed=0, ess=10_000.0, retained=STEPS * THINNING, thinning=THINNING):
    """A converged posterior's record (format 4) at the bench's default settings, with the fields
    the rule reads: 25,000 retained steps of 8 walkers (200,000 draws, the minimum) stored every
    50th; each coordinate's recorded ESS ``ess`` and chain 60 tau long."""
    return {
        "format_version": 4,
        "spec": {"sha256": "1" * 64},
        "fit_definition": {"identity": "2" * 64},
        "emulator": "3" * 64,
        "training": {"identity": "4" * 64, "sets": ["design"]},
        "reducer_set_identity": "5" * 64,
        "sampled": list(SAMPLED),
        "region_settings": {"n": 256, "seed": seed, "substeps": 10, "inert": 0.5},
        "region_empty": False,
        "settings": {
            "walkers": WALKERS,
            "ess_target": 1000,
            "min_draws": 200_000,
            "rhat_max": 1.1,
            "posterior_seed": posterior_seed,
        },
        "convergence": {
            "estimator": "tau: ...",
            "retained_steps": retained,
            "stored_thinning": thinning,
            "converged": True,
            "burn_in_steps": retained,
            "settled": {"last_change_step": 5000, "taus": 40.0, "required_taus": 5, "met": True},
            "resets": {"last_step": 5000},
            "parameters": [
                {
                    "name": name,
                    "window_found": True,
                    "tau": retained / 60.0,
                    "ess": ess,
                    "rhat": 1.01,
                    "chain_taus": 60.0,
                }
                for name in SAMPLED
            ],
            "shortfall": [],
        },
    }


def chain(seed=0):
    """Independent draws: ``a`` and ``b`` N(0.5, 0.05^2), the inert coordinate uniform; shape
    (steps, walkers, 3)."""
    rng = np.random.default_rng(seed)
    draws = 0.5 + SD * rng.standard_normal((STEPS, WALKERS, 3))
    draws[:, :, 2] = rng.random((STEPS, WALKERS))
    return draws


def short(record, name="a", kinds=("chain_length",)):
    """``record`` recorded as unconverged with a shortfall of ``kinds`` in ``name``."""
    record["convergence"]["converged"] = False
    record["convergence"]["shortfall"].append(
        {"name": name, "reason": "as recorded", "kinds": list(kinds)}
    )
    return record


def pair(primary=None, independent=None, draws=None, other_draws=None):
    """The primary (region seed 1, posterior seed 0) and the independent posterior (region seed 2,
    posterior seed 4), converged, of independent draws."""
    return (
        PosteriorDraws("primary/posterior.json", primary or document(1), chain(0) if draws is None else draws),
        PosteriorDraws(
            "independent/posterior.json",
            independent or document(2, 4),
            chain(1) if other_draws is None else other_draws,
        ),
    )  # fmt: skip


def coordinate(record, name):
    return next(entry for entry in record["coordinates"] if entry["name"] == name)


class TestVerdicts(unittest.TestCase):
    """The verdict of one quantile and of several, and the quantiles' errors."""

    def test_the_constants(self):
        self.assertEqual((AGREEMENT_TOLERANCE, WIDTH_FRACTION, RESOLUTION_ERRORS), (0.02, 0.1, 3.0))
        self.assertEqual((AGREEMENT_QUANTILES, MIN_AGREEMENT_TAUS), ((0.05, 0.50, 0.95), 20))
        self.assertEqual(SETTINGS, ("ess_target", "rhat_max", "min_draws"))
        self.assertEqual(
            tuple(key for key, _ in DISTINCT), ("region_settings.seed", "settings.posterior_seed")
        )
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
                "region_empty",
            ),
        )

    def test_the_quantile_verdict_at_its_boundaries(self):
        rows = (
            # (delta, tolerance, resolution, verdict)
            (0.01, 0.02, 0.019, AGREE),
            (0.02, 0.02, 0.019, AGREE),  # |delta| at the tolerance
            (-0.02, 0.02, 0.019, AGREE),
            (0.039, 0.02, 0.019, NOT_TESTED),  # at the tolerance plus the resolution
            (0.03901, 0.02, 0.019, DISAGREE),
            (-0.05, 0.02, 0.01, DISAGREE),
            (0.0, 0.02, 0.02, NOT_TESTED),  # the resolution at the tolerance
            (0.5, 0.02, 0.03, NOT_TESTED),  # unresolved, however far apart
            (0.0, 0.02, math.inf, NOT_TESTED),
        )
        for delta, tolerance, resolution, verdict in rows:
            with self.subTest(row=(delta, tolerance, resolution)):
                self.assertEqual(quantile_verdict(delta, tolerance, resolution), verdict)

    def test_the_combined_verdict(self):
        for verdicts, combined in (
            ((AGREE, AGREE, AGREE), AGREE),
            ((AGREE, NOT_TESTED, AGREE), NOT_TESTED),
            ((NOT_TESTED, DISAGREE, AGREE), DISAGREE),
        ):
            with self.subTest(verdicts=verdicts):
                self.assertEqual(combined_verdict(verdicts), combined)

    def test_known_good_the_resolution_of_independent_draws(self):
        """For 100,000 independent uniform draws (200 steps of 500 walkers) each indicator's ESS
        is within 5% of the draws' count, and each resolution within 15% of the interval's closed
        form ``3 sqrt(p (1 - p) / n)`` (a uniform's quantile function is the identity; the larger of
        two sampled half-widths, each a difference of order statistics a few hundred draws apart). Walkers
        that never cross the median (half of them always below it, half always above) give its
        indicator no window within the chain: its ESS is 0 and its resolution infinite."""
        p = np.array(AGREEMENT_QUANTILES)
        n = 100_000
        resolved = quantile_resolution(np.random.default_rng(0).random((200, 500)))
        np.testing.assert_allclose(resolved.ess, n, rtol=0.05)
        np.testing.assert_allclose(resolved.resolution, 3 * np.sqrt(p * (1 - p) / n), rtol=0.15)
        split = np.random.default_rng(1).random((200, 500))
        split[:, :250] *= 0.5
        split[:, 250:] = 0.5 + 0.5 * split[:, 250:]
        stuck = quantile_resolution(split)
        self.assertEqual((stuck.ess[1], stuck.resolution[1]), (0.0, math.inf))


class TestJudgement(unittest.TestCase):
    """The pair's judgement at a real ESS."""

    def test_known_good_independent_draws_of_one_posterior_pass(self):
        """Two sets of 4,000 independent draws of one posterior, each recorded with ESS 4,000:
        every searched coordinate agrees within its tolerance, ``min(0.02, 0.1 x`` the pooled 90%
        width``)`` (about 0.0164 for an sd of 0.05), and the pair passes in mode ``converged``. The
        inert coordinate is judged against the uniform and reported, not gated: at ESS 4,000 its
        median's resolution, about 0.024, is not below 0.02, so it is not tested, and the pair
        still passes."""
        primary, independent = pair()
        record = posterior_agreement(primary, independent)
        self.assertEqual(
            (record["format_version"], record["verdict"], record["mode"], record["rule"]),
            (FORMAT_VERSION, PASS, CONVERGED, AGREEMENT_RULE),
        )
        self.assertEqual([entry["name"] for entry in record["coordinates"]], ["a", "b"])
        for d, entry in enumerate(record["coordinates"]):
            pooled = np.concatenate(
                [primary.chain[:, :, d].ravel(), independent.chain[:, :, d].ravel()]
            )
            width = np.quantile(pooled, 0.95) - np.quantile(pooled, 0.05)
            self.assertAlmostEqual(entry["tolerance"], min(0.02, 0.1 * width), places=12)
            self.assertEqual(entry["verdict"], AGREE)
            expected = np.quantile(primary.chain[:, :, d], AGREEMENT_QUANTILES)
            np.testing.assert_allclose([q["primary"] for q in entry["quantiles"]], expected)
        self.assertEqual(record["inert"]["primary"]["verdict"], NOT_TESTED)
        median = record["inert"]["primary"]["quantiles"][1]
        self.assertAlmostEqual(median["resolution"], 3 * math.sqrt(0.25 / DRAWS), delta=0.003)
        self.assertTrue(record["rules_met"])
        json.dumps(record, allow_nan=False)  # a JSON record as written

    def test_known_bad_a_shifted_coordinate_fails_naming_it(self):
        """The independent posterior's ``b`` shifted by 0.03, about twice its tolerance and far
        beyond the resolution: ``b`` disagrees at every quantile, ``a`` still agrees, and the pair
        fails; either posterior may be the shifted one."""
        for side in ("primary", "independent"):
            with self.subTest(side=side):
                moved = chain(1 if side == "independent" else 0)
                moved[:, :, 1] += 0.03
                draws = {"draws": moved} if side == "primary" else {"other_draws": moved}
                record = posterior_agreement(*pair(**draws))
                self.assertEqual(record["verdict"], FAIL)
                self.assertEqual(coordinate(record, "a")["verdict"], AGREE)
                b = coordinate(record, "b")
                self.assertEqual([q["verdict"] for q in b["quantiles"]], [DISAGREE] * 3)
                self.assertEqual(record["largest_excess"]["coordinate"], "b")
                self.assertTrue(record["rules_met"])

    def test_an_unresolved_coordinate_is_not_tested_never_passed(self):
        """A near-uniform searched coordinate of 4,000 draws, whose median's combined resolution
        is about 0.034 (``3 sqrt(0.25 / 4,000)``, combined over the two), cannot resolve 0.02: it
        is not tested and so is the pair, the rules met."""
        uniform = [chain(seed) for seed in (0, 1)]
        for seed, draws in enumerate(uniform):
            draws[:, :, 0] = np.random.default_rng(10 + seed).random((STEPS, WALKERS))
        record = posterior_agreement(*pair(None, None, *uniform))
        a = coordinate(record, "a")
        self.assertEqual(a["verdict"], NOT_TESTED)
        expected = math.sqrt(2) * 3 * math.sqrt(0.25 / DRAWS)
        self.assertAlmostEqual(a["quantiles"][1]["resolution"], expected, delta=0.004)
        self.assertEqual((record["verdict"], record["rules_met"]), (NOT_TESTED, True))

    def test_a_low_density_gap_at_a_quantile_is_not_tested_never_disagree(self):
        """Two draws of one posterior of two equal modes, N(0.3, 0.03^2) and N(0.7, 0.03^2), with a
        thin bridge (1% uniform on [0.4, 0.6]): each sample median falls in either mode, so the two
        often differ by about 0.4; the order-statistic interval spans the gap, so the median is
        not tested on each of 20 seed pairs, never disagree."""

        def bimodal(seed):
            rng = np.random.default_rng(seed)
            draws = np.where(rng.random(DRAWS) < 0.5, 0.3, 0.7) + 0.03 * rng.standard_normal(DRAWS)
            bridge = rng.random(DRAWS) < 0.01
            draws[bridge] = rng.uniform(0.4, 0.6, int(bridge.sum()))
            full = chain(seed)
            full[:, :, 0] = draws.reshape(STEPS, WALKERS)
            return full

        for seed in range(20):
            record = posterior_agreement(
                *pair(None, None, bimodal(2 * seed), bimodal(2 * seed + 1))
            )
            median = coordinate(record, "a")["quantiles"][1]
            with self.subTest(seed=seed, delta=median["delta"]):
                self.assertEqual(median["verdict"], NOT_TESTED)
                self.assertNotEqual(record["verdict"], FAIL)

    def test_known_good_two_correlated_chains_of_the_sampler(self):
        """The sampler at seeds 0 and 1 on a four-dimensional Gaussian (sds 0.01 to 0.1 along a
        rotation, 16 walkers, 30,000 steps, 15,000 retained, tau about 15), its first two
        coordinates judged as ``a`` and ``b`` and its third as the inert one: every quantile of
        the searched coordinates agrees or is not tested, none disagrees."""
        rng = np.random.default_rng(1)
        rotation, _ = np.linalg.qr(rng.standard_normal((4, 4)))
        precision = np.linalg.inv(rotation @ np.diag(np.geomspace(0.01, 0.1, 4) ** 2) @ rotation.T)

        def log_p(x):
            y = x - 0.5
            return -0.5 * np.einsum("ij,jk,ik->i", y, precision, y)

        starts = 0.5 + 0.02 * np.random.default_rng(3).standard_normal((16, 4))
        settings = SamplerSettings(walkers=16, ess=10, min_draws=10**9, max_steps=30_000)
        chains = [ensemble_sampler(log_p, starts, 16, seed, settings).chain for seed in (0, 1)]
        records = []
        for region_seed, posterior_seed in ((1, 0), (2, 4)):
            record = document(region_seed, posterior_seed, retained=15_000, thinning=1)
            record["settings"]["walkers"] = 16
            records.append(record)
        record = posterior_agreement(
            PosteriorDraws("primary/posterior.json", records[0], chains[0][:, :, :3]),
            PosteriorDraws("independent/posterior.json", records[1], chains[1][:, :, :3]),
        )
        verdicts = [q["verdict"] for c in record["coordinates"] for q in c["quantiles"]]
        self.assertNotIn(DISAGREE, verdicts)
        self.assertIn(AGREE, verdicts)
        self.assertNotEqual(record["verdict"], FAIL)

    def test_known_limit_a_disagreement_below_the_5_percent_quantile_passes(self):
        """Two posteriors short of chain length (25 tau, above the 20 tau floor) whose ``b``
        differs only in its lowest 1% of draws, moved down to 0.1 in the independent one (a lobe one
        chain found and the other did not, of the real one's mass): the compared quantiles and the
        densities at them are unchanged, so the pair passes. The rule compares central intervals
        and is blind to such a tail."""
        draws, other = chain(0), chain(0).copy()
        values = other[:, :, 1]
        values[values < np.quantile(values, 0.01)] = 0.1
        records = [short(document(1)), short(document(2, 4))]
        for record in records:
            record["convergence"]["parameters"][0]["chain_taus"] = 25.0
        record = posterior_agreement(*pair(*records, draws, other))
        self.assertEqual((record["verdict"], record["mode"]), (PASS, AGREEMENT))
        self.assertLess(np.quantile(other[:, :, 1], 0.005), 0.11)


class TestRules(unittest.TestCase):
    """Each posterior's own conditions and the pair's refusals."""

    def test_known_good_a_chain_length_shortfall_alone_passes_in_agreement_mode(self):
        for side in ("primary", "independent", "both"):
            with self.subTest(side=side):
                primary = short(document(1)) if side in ("primary", "both") else None
                independent = (
                    short(document(2, 4), "b") if side in ("independent", "both") else None
                )
                record = posterior_agreement(*pair(primary, independent))
                self.assertEqual((record["verdict"], record["mode"]), (PASS, AGREEMENT))
                for judged in record["posteriors"].values():
                    self.assertEqual((judged["unmet"], judged["rules_met"]), ([], True))

    def test_known_bad_each_other_unmet_condition_fails_naming_it(self):
        def entry(record, name="a"):
            return next(e for e in record["convergence"]["parameters"] if e["name"] == name)

        def put(key, value, name="a"):
            def change(record):
                entry(record, name)[key] = value

            return change

        def window(record):  # its ESS is below the target too: not judged without the window
            entry(record)["window_found"] = False
            entry(record)["ess"] = 900.0

        def draws_short(record):
            record["settings"]["min_draws"] = 200_000
            record["convergence"]["retained_steps"] = 24_951  # still 500 stored steps

        def unsettled(record):
            record["convergence"]["settled"]["met"] = False

        def other_kind(record):
            short(record, "b", ("chain_length", "rhat"))

        def beside_its_figure(record):  # as the sampler records it: the figure and its kind
            entry(record)["rhat"] = 1.2
            short(record, "a", ("rhat",))

        cases = (
            ("rhat above the bound", put("rhat", 1.12), "a: split R-hat 1.1200 above 1.1"),
            ("rhat unavailable", put("rhat", None), "a: split R-hat unavailable"),
            ("ESS below the target", put("ess", 900.0), "a: ESS 900 below 1000"),
            ("window not found", window, "a: window not found"),
            ("a chain below 20 tau", put("chain_taus", 19.9), "a: chain length 19.9 tau, below 20 tau"),
            ("chain length unavailable", put("chain_taus", None), "a: chain length unavailable, below 20 tau"),
            ("draws short", draws_short, "the retained draws (24951 steps x 8 walkers) are below the minimum 200000"),
            ("unsettled", unsettled, "the retained chain is not settled"),
            ("another shortfall kind", other_kind, "b: shortfall rhat"),
            ("a kind beside its figure", beside_its_figure, "a: split R-hat 1.2000 above 1.1"),
        )  # fmt: skip
        for name, change, unmet in cases:
            for role in ("primary", "independent"):
                with self.subTest(case=name, role=role):
                    records = {"primary": document(1), "independent": document(2, 4)}
                    change(records[role])
                    record = posterior_agreement(*pair(records["primary"], records["independent"]))
                    self.assertEqual(record["verdict"], FAIL)
                    judged = record["posteriors"][role]
                    self.assertEqual(judged["unmet"], [unmet])  # listed once
                    other = "independent" if role == "primary" else "primary"
                    self.assertEqual(record["posteriors"][other]["unmet"], [])

    def test_the_settling_of_a_format_2_or_3_record_is_computed(self):
        """Formats 2 and 3 record no ``settled``: it is the burn-in (25,000 steps) less the last
        reset's step (none in format 2) against five times the largest ``tau`` (about 417): met
        for format 2 and for format 3 with its last reset at 5,000, unmet with it at 23,000, and
        unjudged (the pair not tested, never PASS) for a format-3 record without its resets or a
        record whose ``tau`` is null."""

        def older(version, last_step=None, tau=True):
            record = document(2, 4)
            record["format_version"] = version
            del record["convergence"]["settled"]
            if last_step is None:
                del record["convergence"]["resets"]
            else:
                record["convergence"]["resets"]["last_step"] = last_step
            if not tau:
                record["convergence"]["parameters"][1]["tau"] = None
            return record

        for record, verdict, unmet, unjudged in (
            (older(2), PASS, [], []),
            (older(3, 5_000), PASS, [], []),
            (older(3, 23_000), FAIL, ["the retained chain is not settled"], []),
            (older(3), NOT_TESTED, [], ["the settling cannot be judged from the record"]),
            (
                older(2, tau=False),
                NOT_TESTED,
                [],
                ["the settling cannot be judged from the record"],
            ),
        ):
            with self.subTest(version=record["format_version"], verdict=verdict, unjudged=unjudged):
                judged = posterior_agreement(*pair(independent=record))
                independent = judged["posteriors"]["independent"]
                self.assertEqual(
                    (judged["verdict"], independent["unmet"], independent["unjudged"]),
                    (verdict, unmet, unjudged),
                )

    def test_the_unmet_conditions_are_listed_in_order(self):
        record = document(2, 4)
        b, inert = record["convergence"]["parameters"][1:]
        inert["rhat"], b["window_found"], b["rhat"] = 1.2, False, None
        record["convergence"]["retained_steps"] = 24_951
        short(record, "a", ("chain_length", "ess"))
        judged = posterior_agreement(*pair(independent=record))["posteriors"]["independent"]
        self.assertEqual(
            judged["unmet"],
            [
                "b: window not found",
                "b: split R-hat unavailable",
                "inert: split R-hat 1.2000 above 1.1",
                "the retained draws (24951 steps x 8 walkers) are below the minimum 200000",
                "a: shortfall ess",
            ],
        )

    def test_known_bad_a_pair_that_is_not_one_calibration_or_not_independent_is_refused(self):
        def changed(key, value, record=None):
            record = record or document(2, 4)
            *path, last = key.split(".")
            holder = record
            for part in path:
                holder = holder[part]
            holder[last] = value
            return record

        for key, _ in SHARED:
            with self.subTest(key=key):
                value = {"sampled": ["x", "y", "z"], "region_empty": True}.get(key, 7)
                with self.assertRaises(PosteriorAgreementError) as caught:
                    posterior_agreement(*pair(independent=changed(key, value)))
                self.assertIn(f"independent/posterior.json: {key} ", str(caught.exception))
        for independent, refused in (
            (document(1, 4), "region_settings.seed 1, the primary's: an independent posterior needs another region seed"),
            (document(2, 0), "settings.posterior_seed 0, the primary's: an independent posterior needs another posterior seed"),
        ):  # fmt: skip
            with self.subTest(refused=refused):
                with self.assertRaises(PosteriorAgreementError) as caught:
                    posterior_agreement(*pair(independent=independent))
                self.assertIn(f"independent/posterior.json: {refused}", str(caught.exception))

        class Refused(ValueError):
            pass

        with self.assertRaises(Refused):
            posterior_agreement(*pair(independent=document(1)), Refused)

    def test_known_bad_settings_below_the_defaults_or_unequal_are_refused(self):
        """Each judging setting beyond the bench's default on either side is refused, naming it
        and the file; a stricter one is judged when both record it, and refused when only one
        does."""
        for key, value in (("ess_target", 999), ("rhat_max", 1.11), ("min_draws", 199_999)):
            for role in ("primary", "independent"):
                with self.subTest(key=key, role=role):
                    records = {"primary": document(1), "independent": document(2, 4)}
                    records[role]["settings"][key] = value
                    with self.assertRaises(PosteriorAgreementError) as caught:
                        posterior_agreement(*pair(records["primary"], records["independent"]))
                    self.assertIn(
                        f"{role}/posterior.json: settings.{key} {value!r}, not "
                        f"{'at most' if key == 'rhat_max' else 'at least'} the bench's default",
                        str(caught.exception),
                    )
        stricter = [document(1), document(2, 4)]
        for record in stricter:
            record["settings"]["ess_target"] = 2000
        self.assertEqual(posterior_agreement(*pair(*stricter))["verdict"], PASS)
        with self.assertRaises(PosteriorAgreementError) as caught:
            posterior_agreement(*pair(stricter[0]))
        self.assertIn(
            "independent/posterior.json: settings.ess_target 1000, not the primary's 2000",
            str(caught.exception),
        )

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
                "a format-4 record without its settling",
                drop("convergence", "settled"),
                None,
                "convergence.settled: no such field",
            ),
            (
                "a settling flag that is not a flag",
                put("yes", "convergence", "settled", "met"),
                None,
                "convergence.settled.met: 'yes' is not true or false",
            ),
            (
                "a thinning of 0",
                put(0, "convergence", "stored_thinning"),
                None,
                "convergence.stored_thinning: 0 is not a positive integer",
            ),
            (
                "retained steps as text",
                put("500", "convergence", "retained_steps"),
                None,
                "convergence.retained_steps: '500' is not a positive integer",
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
                "not (8334, 8, 3) (8334 steps: the 25000 retained, every 3; settings.walkers 8; "
                "3 sampled coordinates)",
            ),
            ("burned again", None, chain()[STEPS // 2 :], "shape (250, 8, 3), not (500, 8, 3)"),
            ("another walker count", None, chain()[:, :6], "shape (500, 6, 3), not (500, 8, 3)"),
            (
                "another coordinate count",
                None,
                chain()[:, :, :2],
                "shape (500, 8, 2), not (500, 8, 3)",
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

    def test_the_verdict_line_states_the_verdict_mode_coordinates_and_shortfalls(self):
        passed = posterior_agreement(*pair(short(document(1))))
        self.assertEqual(
            verdict_line(passed),
            "PASS (mode agreement; every searched coordinate agrees; inert coordinate against "
            "uniform: primary not tested, independent not tested (not gated); primary: short a "
            "chain_length; independent: converged)",
        )
        primary, independent = document(1), document(2, 4)
        independent["convergence"]["parameters"][1]["rhat"] = 1.3
        moved = chain(1)
        moved[:, :, 1] += 0.03
        line = verdict_line(posterior_agreement(*pair(primary, independent, other_draws=moved)))
        self.assertRegex(
            line,
            r"^FAIL \(mode converged; b disagree \(\|delta\| 0\.0[0-9]{3}, tolerance 0\.01[0-9]{2}\); "
            r".*; independent unmet: b: split R-hat 1\.3000 above 1\.1\)$",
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
    seed 5 and the control's second region (seed 3, 60 steps, unconverged), each record raised in
    memory to what the rules take (:func:`test_plant.judgeable`) and the resolution made fine, as
    test_plant's ``TestScoreWithAnIndependentRegion.scored`` makes it."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.twin = test_plant.twin_region(cls.region, class_tmp_path(cls) / "seed-5", 5)

    def agree(self, *regions):
        arguments = [item for region in regions for item in ("--region", str(region))]
        before = test_plant.files_under(self.base / "store", *regions)
        real = agreement_module.load_inputs

        def load(*arguments, **options):
            inputs = real(*arguments, **options)
            test_plant.judgeable(inputs)
            return inputs

        with mock.patch.object(agreement_module, "load_inputs", load), mock.patch.object(
            agreement_module, "RESOLUTION_ERRORS", 1e-9
        ):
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
        self.assertEqual(record["verdict"], "PASS")
        self.assertTrue(
            all(q["delta"] == 0.0 for c in record["coordinates"] for q in c["quantiles"])
        )
        self.assertEqual(
            record["posteriors"]["independent"]["file"], str(self.twin / "posterior.json")
        )

    def test_known_bad_an_unconverged_independent_posterior_fails_with_exit_0(self):
        status, out, err = self.agree(self.region, self.other_region)
        self.assertEqual(status, 0, err)
        self.assertTrue(out.startswith("posterior-agree: FAIL ("), out)
        record = json.loads(out.partition("\n")[2])
        self.assertTrue(record["posteriors"]["independent"]["unmet"])
        deltas = [abs(q["delta"]) for c in record["coordinates"] for q in c["quantiles"]]
        self.assertGreater(max(deltas), 0)  # its own draws are compared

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
