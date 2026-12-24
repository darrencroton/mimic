"""The posterior agreement rule (:mod:`mimic_bench.posterior_agreement`) and ``posterior-agree``.

* The quantile verdict at its boundaries (table-driven), the combined verdict, and the resolution:
  the indicator's ESS of independent draws near their count, the order-statistic interval of a
  uniform at its closed form, and an infinite resolution where the indicator's ``tau`` is not
  settled; the indicator's split R-hat near 1 for independent draws and far above its bound for a
  walker held in a tail.
* On hand-built records and chains of independent draws (each record internally consistent, as
  the sampler writes one: its walkers, retained steps, stored thinning, each coordinate's ``tau``,
  chain length and ESS, and its settling): a known-good pair passes, every
  searched coordinate agreeing and the inert coordinate reported against the uniform, not gated;
  the known-bad pair, one coordinate shifted by 0.03 (about two of its tolerance), fails, naming
  it; a near-uniform coordinate whose draws cannot resolve 0.02 is not tested, never a pass; two
  draws of one balanced bimodal posterior with a thin bridge, whose medians fall in either mode,
  are not tested, never disagree; one walker held in a narrow tail mode of 36 or 128, which a
  coordinate's R-hat passes, leaves the quantiles it is held beyond not tested, never disagree,
  however little it moves the indicator's R-hat; and the known limit: two unconverged chains that
  disagree only below their 5% quantile pass.
* Two converged chains of the sampler at two seeds on a correlated Gaussian, each with its own
  convergence record: the pair passes.
* The rules: a chain-length shortfall alone passes in mode ``agreement``; each other unmet
  condition (an R-hat or ESS beyond the recorded bound, a window not found, an unavailable R-hat, a
  chain shorter than 20 tau, the minimum draws, an unsettled chain, a shortfall of another kind)
  fails, naming it; a pair of two calibrations, of one region or posterior seed, of other judging
  settings or of settings below the bench's defaults is refused, naming the field; a stored chain
  that is not the recorded retained chain is refused.
* ``posterior-agree`` on the planted control of ``test_plant`` (its P1 region, a copy recorded at
  another region seed and its real unconverged second region), under the fixture's setting floors
  (:func:`test_plant.judgeable`): it prints the verdict line and the record, writes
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
import scipy.stats

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.posterior_agreement as agreement_module  # noqa: E402
import test_plant  # noqa: E402
from common import class_tmp_path  # noqa: E402
from mimic_bench.posterior import (  # noqa: E402
    MAX_STORED_STEPS,
    SETTLE_TAUS,
    SamplerSettings,
    convergence_json,
    ensemble_sampler,
    split_rhat,
)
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
    coordinate_agreement,
    indicator_rhat,
    mixed,
    posterior_agreement,
    quantile_resolution,
    quantile_verdict,
    verdict_line,
)

SAMPLED = ["a", "b", "inert"]
WALKERS, STEPS, CHAIN_TAUS = 20, 10_000, 50.0
"""The fixture posterior: 20 walkers, 10,000 retained steps (200,000 draws, the minimum), stored
whole (below ``MAX_STORED_STEPS``), each coordinate's chain 50 tau long (ESS 1,000)."""
DRAWS = STEPS * WALKERS
LAST_CHANGE = 5000
"""The last reset or step-size update, as the sampler's defaults leave it."""
SD = 0.05


def sized(record, walkers=None, retained=None, **chain_taus):
    """``record`` with its walkers, its retained steps and the named coordinates' chain lengths (in
    tau) set, and what follows from them as the sampler computes it: the stored thinning, a burn-in
    as long as the retained chain, each coordinate's ``tau`` (retained steps over its chain length)
    and ESS (walkers times its chain length), and the settling against the largest ``tau``."""
    settings, convergence = record["settings"], record["convergence"]
    settings["walkers"] = walkers or settings["walkers"]
    retained = retained or convergence["retained_steps"]
    convergence.update(
        retained_steps=retained,
        burn_in_steps=retained,
        stored_thinning=max(1, math.ceil(retained / MAX_STORED_STEPS)),
    )
    for entry in convergence["parameters"]:
        taus = chain_taus.get(entry["name"], entry.get("chain_taus", CHAIN_TAUS))
        entry.update(chain_taus=taus, tau=retained / taus, ess=settings["walkers"] * taus)
    taus = (retained - LAST_CHANGE) / max(entry["tau"] for entry in convergence["parameters"])
    convergence["settled"] = {
        "last_change_step": LAST_CHANGE,
        "taus": taus,
        "required_taus": SETTLE_TAUS,
        "met": taus >= SETTLE_TAUS,
    }
    return record


def document(seed=1, posterior_seed=0):
    """A converged posterior's record (format 4) at the bench's default settings, with the fields
    the rule reads, :func:`sized` at the fixture's walkers and retained steps."""
    record = {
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
            "retained_steps": STEPS,
            "converged": True,
            "resets": {"last_step": LAST_CHANGE},
            "parameters": [{"name": name, "window_found": True, "rhat": 1.01} for name in SAMPLED],
            "shortfall": [],
        },
    }
    return sized(record)


def chain(seed=0, record=None):
    """Independent draws of the stored chain ``record`` (:func:`document` when not given)
    describes: ``a`` and ``b`` N(0.5, 0.05^2), the inert coordinate uniform; shape (stored steps,
    walkers, 3)."""
    convergence = (record or document())["convergence"]
    steps = math.ceil(convergence["retained_steps"] / convergence["stored_thinning"])
    walkers = (record or document())["settings"]["walkers"]
    rng = np.random.default_rng(seed)
    draws = 0.5 + SD * rng.standard_normal((steps, walkers, 3))
    draws[:, :, 2] = rng.random((steps, walkers))
    return draws


def short(record, name="a", kinds=("chain_length",)):
    """``record`` recorded as unconverged with a shortfall of ``kinds`` in ``name``; with
    ``chain_length`` among them, its chain 25 tau long over 48 walkers (ESS 1,200)."""
    if "chain_length" in kinds:
        sized(record, walkers=48, **{name: 25.0})
    record["convergence"]["converged"] = False
    record["convergence"]["shortfall"].append(
        {"name": name, "reason": "as recorded", "kinds": list(kinds)}
    )
    return record


def pair(primary=None, independent=None, draws=None, other_draws=None):
    """The primary (region seed 1, posterior seed 0) and the independent posterior (region seed 2,
    posterior seed 4), converged unless given, each of independent draws of its record's stored
    chain unless given."""
    primary, independent = primary or document(1), independent or document(2, 4)
    return (
        PosteriorDraws("primary/posterior.json", primary, chain(0, primary) if draws is None else draws),
        PosteriorDraws(
            "independent/posterior.json",
            independent,
            chain(1, independent) if other_draws is None else other_draws,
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
            # (delta, tolerance, resolution, mixed, verdict)
            (0.01, 0.02, 0.019, True, AGREE),
            (0.02, 0.02, 0.019, True, AGREE),  # |delta| at the tolerance
            (-0.02, 0.02, 0.019, True, AGREE),
            (0.039, 0.02, 0.019, True, NOT_TESTED),  # at the tolerance plus the resolution
            (0.03901, 0.02, 0.019, True, DISAGREE),
            (-0.05, 0.02, 0.01, True, DISAGREE),
            (0.0, 0.02, 0.02, True, NOT_TESTED),  # the resolution at the tolerance
            (0.5, 0.02, 0.03, True, NOT_TESTED),  # unresolved, however far apart
            (0.0, 0.02, math.inf, True, NOT_TESTED),
            (0.0, 0.02, 0.001, False, NOT_TESTED),  # an indicator's R-hat above its bound
            (0.5, 0.02, 0.001, False, NOT_TESTED),
        )
        for delta, tolerance, resolution, is_mixed, verdict in rows:
            with self.subTest(row=(delta, tolerance, resolution, is_mixed)):
                self.assertEqual(quantile_verdict(delta, tolerance, resolution, is_mixed), verdict)
        self.assertEqual(
            [
                mixed([1.1], [0]),
                mixed([1.0, 1.1001], [0, 0]),
                mixed([math.nan], [0]),
                mixed([math.inf], [0]),
                mixed([1.0, 1.0], [0, 1]),
            ],
            [True, False, False, False, False],
        )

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
        indicator no window within the chain: its ESS is 0 and its resolution infinite. The
        indicators' split R-hat is within 0.01 of 1 for the independent draws, infinite for the
        split walkers' median (every sequence constant, the walkers apart), and NaN for a chain of
        fewer than 4 steps; no independent walker is held on a quantile's minority side, and every
        split walker is held on either side of the median."""
        p = np.array(AGREEMENT_QUANTILES)
        n = 100_000
        resolved = quantile_resolution(np.random.default_rng(0).random((200, 500)))
        np.testing.assert_allclose(resolved.ess, n, rtol=0.05)
        np.testing.assert_allclose(resolved.resolution, 3 * np.sqrt(p * (1 - p) / n), rtol=0.15)
        split = np.random.default_rng(1).random((200, 500))
        split[:, :250] *= 0.5
        split[:, 250:] = 0.5 + 0.5 * split[:, 250:]
        stuck = quantile_resolution(split)
        self.assertEqual(
            (stuck.ess[1], stuck.resolution[1], stuck.rhat[1]), (0.0, math.inf, math.inf)
        )
        np.testing.assert_allclose(resolved.rhat, 1.0, atol=0.01)
        self.assertEqual((resolved.held.tolist(), int(stuck.held[1])), ([0, 0, 0], 500))
        self.assertTrue(math.isnan(indicator_rhat(np.array([[0.0, 1.0]] * 3))))


class TestJudgement(unittest.TestCase):
    """The pair's judgement at a real ESS."""

    def test_known_good_independent_draws_of_one_posterior_pass(self):
        """Two sets of 200,000 independent draws of one posterior: every searched coordinate agrees
        within its tolerance, ``min(0.02, 0.1 x`` the pooled 90% width``)`` (about 0.0164 for an sd
        of 0.05), and the pair passes in mode ``converged``. The inert coordinate is judged against
        the uniform and reported, not gated: its median's resolution is about ``3 sqrt(0.25 /
        200,000)``, 0.0034, and it agrees."""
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
        self.assertEqual(record["inert"]["primary"]["verdict"], AGREE)
        median = record["inert"]["primary"]["quantiles"][1]
        self.assertAlmostEqual(median["resolution"], 3 * math.sqrt(0.25 / DRAWS), delta=0.0005)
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
        """A near-uniform searched coordinate held for 50 steps at a time (an indicator ESS of
        about 4,000 of the 200,000 draws), whose median's combined resolution is about 0.034
        (``3 sqrt(0.25 / 4,000)``, combined over the two), cannot resolve 0.02: it is not tested
        and so is the pair, the rules met."""
        uniform = [chain(seed) for seed in (0, 1)]
        for seed, draws in enumerate(uniform):
            held = np.random.default_rng(10 + seed).random((STEPS // 50, WALKERS))
            draws[:, :, 0] = held.repeat(50, axis=0)
        record = posterior_agreement(*pair(None, None, *uniform))
        a = coordinate(record, "a")
        self.assertEqual(a["verdict"], NOT_TESTED)
        expected = math.sqrt(2) * 3 * math.sqrt(0.25 / 4000)
        self.assertAlmostEqual(a["quantiles"][1]["resolution"], expected, delta=0.006)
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
        """The sampler at posterior seeds 0 and 4 on a correlated Gaussian in ``a`` and ``b`` (sds
        0.01 and 0.05 along a rotation) and a uniform inert coordinate, 32 walkers at the bench's
        default settings, each posterior with the convergence record the sampler wrote: each
        converges at 15,000 steps (7,500 retained, largest tau about 13), no quantile disagrees,
        and the pair passes (measured: every searched quantile agrees, each indicator's ESS about
        24,000 to 28,000 and its split R-hat at most 1.002)."""
        rng = np.random.default_rng(1)
        rotation, _ = np.linalg.qr(rng.standard_normal((2, 2)))
        precision = np.linalg.inv(rotation @ np.diag([0.01**2, 0.05**2]) @ rotation.T)

        def log_p(x):
            y = x[:, :2] - 0.5
            inside = np.all((x >= 0.0) & (x <= 1.0), axis=1)
            return np.where(inside, -0.5 * np.einsum("ij,jk,ik->i", y, precision, y), -np.inf)

        walkers = 32
        starts = np.column_stack(
            [
                0.5 + 0.02 * np.random.default_rng(3).standard_normal((walkers, 2)),
                np.random.default_rng(4).random(walkers),
            ]
        )
        sides = []
        for role, region_seed, posterior_seed in (("primary", 1, 0), ("independent", 2, 4)):
            sampled = ensemble_sampler(log_p, starts, walkers, posterior_seed, SamplerSettings())
            record = document(region_seed, posterior_seed)
            record["settings"]["walkers"] = walkers
            record["convergence"] = convergence_json(sampled, SAMPLED, inert=2)
            self.assertTrue(record["convergence"]["converged"])
            sides.append(PosteriorDraws(f"{role}/posterior.json", record, sampled.chain))
        record = posterior_agreement(*sides)
        verdicts = [q["verdict"] for c in record["coordinates"] for q in c["quantiles"]]
        self.assertNotIn(DISAGREE, verdicts)
        self.assertEqual((record["verdict"], record["mode"]), (PASS, CONVERGED))

    def test_a_walker_held_in_a_narrow_tail_mode_is_not_tested_never_disagree(self):
        """An autocorrelated chain (AR(1), coefficient 0.9, mapped onto [0.02, 1]) of 36 or 128
        walkers, one of them held in a narrow mode on [0, 0.01] in the primary. The coordinate's
        split R-hat passes (about 1.05 and 1.02). The 5% quantile's indicator is constant in that
        walker, so its ESS and resolution look precise; at 36 walkers the quantiles differ by about
        0.028, a disagreement. The walker is held below the 5% quantile and the median throughout,
        so both are not tested, never disagree, whatever the indicator's split R-hat (about 1.49
        at 36 walkers, 1.086 at 128, below 1.1); the 95% quantile agrees. A walker of a slowly
        mixing chain (coefficient 0.995) that never enters the 5% tail is on its majority side and
        is not counted."""

        def autocorrelated(seed, walkers, steps=6000, coefficient=0.9):
            rng = np.random.default_rng(seed)
            z = np.empty((steps, walkers))
            z[0] = rng.standard_normal(walkers)
            noise = math.sqrt(1 - coefficient**2) * rng.standard_normal((steps, walkers))
            for t in range(1, steps):
                z[t] = coefficient * z[t - 1] + noise[t]
            return 0.02 + 0.98 * scipy.stats.norm.cdf(z)

        for walkers in (36, 128):
            with self.subTest(walkers=walkers):
                held, free = autocorrelated(0, walkers), autocorrelated(1, walkers)
                held[:, 0] = np.random.default_rng(2).uniform(0.0, 0.01, held.shape[0])
                self.assertLess(float(split_rhat(held)[0]), 1.1)
                rows = coordinate_agreement("a", held, free)["quantiles"]
                self.assertEqual([row["held"] for row in rows], [[1, 0], [1, 0], [0, 0]])
                self.assertEqual([row["verdict"] for row in rows], [NOT_TESTED, NOT_TESTED, AGREE])
                if walkers == 36:
                    self.assertGreater(abs(rows[0]["delta"]), rows[0]["resolution"] + 0.02)
                    self.assertGreater(rows[0]["rhat"][0], 1.4)
                else:
                    self.assertLess(rows[0]["rhat"][0], 1.1)
        slow = autocorrelated(5, 36, steps=4000, coefficient=0.995)
        resolved = quantile_resolution(slow)
        self.assertTrue(np.any(np.all(slow > resolved.quantiles[0], axis=0)))
        self.assertEqual(resolved.held.tolist(), [0, 0, 0])

    def test_known_limit_a_disagreement_below_the_5_percent_quantile_passes(self):
        """Two posteriors short of chain length (25 tau, above the 20 tau floor) whose ``b``
        differs only in its lowest 1% of draws, moved down to 0.1 in the independent one (a lobe one
        chain found and the other did not, of the real one's mass): the compared quantiles and the
        densities at them are unchanged, so the pair passes. The rule compares central intervals
        and is blind to such a tail."""
        records = [short(document(1)), short(document(2, 4))]
        draws, other = chain(0, records[0]), chain(0, records[1])
        values = other[:, :, 1]
        values[values < np.quantile(values, 0.01)] = 0.1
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
            sized(record, a=45.0)
            entry(record)["window_found"] = False

        def unsettled(record):  # a reset at 9,500, 2.5 tau before the first retained step
            record["convergence"]["resets"]["last_step"] = 9_500
            record["convergence"]["settled"].update(last_change_step=9_500, taus=2.5, met=False)

        def other_kind(record):
            short(record, "b", ("chain_length", "rhat"))

        def beside_its_figure(record):  # as the sampler records it: the figure and its kind
            entry(record)["rhat"] = 1.2
            short(record, "a", ("rhat",))

        cases = (
            ("rhat above the bound", put("rhat", 1.12), "a: split R-hat 1.1200 above 1.1"),
            ("rhat unavailable", put("rhat", None), "a: split R-hat unavailable"),
            ("ESS below the target", lambda r: sized(r, a=45.0), "a: ESS 900 below 1000"),
            ("window not found", window, "a: window not found"),
            ("a chain below 20 tau", lambda r: sized(r, walkers=64, a=19.9), "a: chain length 19.9 tau, below 20 tau"),
            ("chain length unavailable", put("chain_taus", None), "a: chain length unavailable, below 20 tau"),
            ("draws short", lambda r: sized(r, retained=9_999), "the retained draws (9999 steps x 20 walkers) are below the minimum 200000"),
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
        """Formats 2 and 3 record no ``settled``: it is the burn-in (10,000 steps) less the last
        reset's step (none in format 2) against five times the largest ``tau`` (200): met for
        format 2 and for format 3 with its last reset at 5,000, unmet with it at 9,500, and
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
            (older(3, 9_500), FAIL, ["the retained chain is not settled"], []),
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
        record = sized(document(2, 4), retained=9_999)
        b, inert = record["convergence"]["parameters"][1:]
        inert["rhat"], b["window_found"], b["rhat"] = 1.2, False, None
        short(record, "a", ("ess",))
        judged = posterior_agreement(*pair(independent=record))["posteriors"]["independent"]
        self.assertEqual(
            judged["unmet"],
            [
                "b: window not found",
                "b: split R-hat unavailable",
                "inert: split R-hat 1.2000 above 1.1",
                "the retained draws (9999 steps x 20 walkers) are below the minimum 200000",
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
        stricter = [sized(document(1), walkers=40), sized(document(2, 4), walkers=40)]
        for record in stricter:  # ESS 2,000 over 40 walkers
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
                "not (3334, 20, 3) (3334 steps: the 10000 retained, every 3; settings.walkers 20; "
                "3 sampled coordinates)",
            ),
            (
                "burned again",
                None,
                chain()[STEPS // 2 :],
                "shape (5000, 20, 3), not (10000, 20, 3)",
            ),
            (
                "another walker count",
                None,
                chain()[:, :6],
                "shape (10000, 6, 3), not (10000, 20, 3)",
            ),
            (
                "another coordinate count",
                None,
                chain()[:, :, :2],
                "shape (10000, 20, 2), not (10000, 20, 3)",
            ),
        )
        for name, change, draws, refused in cases:
            with self.subTest(case=name):
                record = document(2, 4)
                if change is not None:
                    change(record)
                with self.assertRaises(PosteriorAgreementError) as caught:
                    stored = chain(1) if draws is None else draws  # the unchanged record's
                    posterior_agreement(*pair(independent=record, other_draws=stored))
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
            "uniform: primary agree, independent agree (not gated); primary: short a "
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
    seed 5 and the control's second region (seed 3, 60 steps, unconverged), under the fixture's
    setting floors (:func:`test_plant.judgeable`) and with the resolution made fine, as
    test_plant's ``TestScoreWithAnIndependentRegion.scored`` judges them."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.twin = test_plant.twin_region(cls.region, class_tmp_path(cls) / "seed-5", 5)

    def agree(self, *regions):
        arguments = [item for region in regions for item in ("--region", str(region))]
        before = test_plant.files_under(self.base / "store", *regions)
        with test_plant.judgeable(), mock.patch.object(agreement_module, "RESOLUTION_ERRORS", 1e-9):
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
