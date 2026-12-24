"""The sampler's step-size mixture and its burn-in resets, on targets with known answers.

Each target is a plain vectorised log density (no emulator, no region), small enough to run in a
few seconds:

* a correlated four-dimensional Gaussian whose every eigen-direction's variance the mixture keeps,
  within four standard errors from the bench's own ``tau``, with and without resets, its walkers
  reset in some chunks though none is stuck;
* the mixture's components drawn at their probabilities (within four binomial sd), the quarter
  step a quarter of the full one along the same difference, the sampler's per-component counts
  adding up to its proposals, and one seed giving one chain, resets included;
* a trap (a lobe of mass 0.005 behind a wall of no density, holding a quarter of the starts, 4 of
  16) that the resets empty, where without them its walkers stay and the retained chain
  over-weights it;
* no reset in the retained chain: every reset at or before the reset horizon and the stopping
  check's burn-in, and a stop the stop rule allows withheld, with its progress line saying so,
  until the burn-in covers the last reset, the last of several included;
* the reset rule on a hand-built chunk;
* the records: the settings and every reset in ``posterior.json``'s ``convergence``, the format
  3 written and format 2 accepted by the format check;
* the known limitation: a real mode of lower log p behind a wall of no density is emptied by the
  resets, and the split R-hat does not show it.
"""

import math
import os
import sys
import unittest
from dataclasses import replace
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.posterior as posterior_module  # noqa: E402
from mimic_bench.posterior import (  # noqa: E402
    DE_MIXTURE,
    FORMAT_VERSION,
    READ_FORMATS,
    RESET_NOTE,
    RESET_STEPS,
    PosteriorError,
    SamplerSettings,
    autocorrelation,
    convergence_json,
    ensemble_sampler,
    refuse_format,
    reset_delta,
    reset_walkers,
    step_factors,
)

D = 4
WALKERS = 16


def gaussian_target():
    """A correlated Gaussian in four dimensions: sds 0.01 to 0.1 along a random rotation, centred
    on 0.5. Returns the log density, the rotation and the sds."""
    rng = np.random.default_rng(1)
    rotation, _ = np.linalg.qr(rng.standard_normal((D, D)))
    sds = np.geomspace(0.01, 0.1, D)
    precision = np.linalg.inv(rotation @ np.diag(sds**2) @ rotation.T)

    def log_p(x):
        y = x - 0.5
        return -0.5 * np.einsum("ij,jk,ik->i", y, precision, y)

    return log_p, rotation, sds


def walled_lobe(mass, sd):
    """log p of a bulk N(0, I) and a lobe N(8 e_1, sd^2 I) of ``mass``, in four dimensions, with
    no density for 2.5 < x_1 < 5.5: a straight move between them crosses nothing, only a jump."""
    centre = np.zeros(D)
    centre[0] = 8.0

    def log_p(x):
        bulk = math.log(1.0 - mass) - 0.5 * np.sum(x**2, axis=1)
        lobe = math.log(mass) - D * math.log(sd) - 0.5 * np.sum(((x - centre) / sd) ** 2, axis=1)
        value = np.logaddexp(bulk, lobe)
        value[(x[:, 0] > 2.5) & (x[:, 0] < 5.5)] = -np.inf
        return value

    return log_p, centre


def lobe_starts(centre, sd, seed):
    """16 starts, a quarter of them (4) in the lobe, the rest in the bulk, each side of the wall."""
    rng = np.random.default_rng(seed)
    starts = rng.standard_normal((WALKERS, D))
    starts[:, 0] = np.minimum(starts[:, 0], 2.4)
    lobe = rng.permutation(WALKERS)[: int(0.3 * WALKERS)]
    starts[lobe] = centre + sd * rng.standard_normal((lobe.size, D))
    starts[lobe, 0] = np.maximum(starts[lobe, 0], 5.6)
    return starts


class TestMixtureKeepsTheTarget(unittest.TestCase):
    """The mixture's component is drawn independently of the walkers, and each component's move is
    symmetric, so the posterior stays invariant: on the correlated Gaussian, the retained chain's
    variance along each eigen-direction is the truth's within four standard errors, the error
    ``sqrt(2 tau / draws)`` from the bench's ``tau``, with resets (the default) and without."""

    def test_known_good_each_eigen_direction_keeps_its_variance(self):
        log_p, rotation, sds = gaussian_target()
        starts = 0.5 + 0.02 * np.random.default_rng(3).standard_normal((WALKERS, D))
        base = SamplerSettings(walkers=WALKERS, ess=10, min_draws=10**9, max_steps=12_000)
        for reset_steps in (RESET_STEPS, 0):
            with self.subTest(reset_steps=reset_steps):
                settings = replace(base, reset_steps=reset_steps)
                chain = ensemble_sampler(log_p, starts, WALKERS, 3, settings)
                self.assertEqual((chain.stopped, chain.steps), ("max_steps", 12_000))
                self.assertTrue(chain.burn >= chain.last_reset)
                # Walkers that mix normally are reset too: a reset does not mean a stuck walker.
                self.assertEqual(bool(chain.resets), reset_steps > 0, chain.resets)
                projected = (chain.chain - 0.5) @ rotation
                tau = autocorrelation(projected).tau
                draws = projected.shape[0] * WALKERS
                ratio = projected.reshape(-1, D).var(axis=0) / sds**2
                z = (ratio - 1.0) / np.sqrt(2.0 * tau / draws)
                self.assertTrue(np.all(np.abs(z) < 4.0), (ratio, z, tau))


class TestMixtureComponents(unittest.TestCase):
    """The step factors are drawn from :data:`DE_MIXTURE` at its probabilities, the sampler counts
    every proposal under one component, and one seed gives one chain."""

    def test_the_mixture_is_a_quarter_step_nine_times_in_ten(self):
        self.assertEqual(DE_MIXTURE, ((0.9, 0.25), (0.1, 1.0)))
        self.assertAlmostEqual(sum(probability for probability, _ in DE_MIXTURE), 1.0)

    def test_known_good_components_drawn_at_their_probabilities(self):
        n = 200_000
        factors, component = step_factors(np.random.default_rng(7), n)
        self.assertEqual(set(np.unique(component)), {0, 1})
        np.testing.assert_array_equal(factors, np.where(component == 0, 0.25, 1.0))
        share = float(np.mean(component == 0))
        self.assertLess(abs(share - 0.9), 4.0 * math.sqrt(0.9 * 0.1 / n), share)

    def test_the_sampler_counts_its_proposals_by_component(self):
        log_p, _, _ = gaussian_target()
        starts = 0.5 + 0.02 * np.random.default_rng(3).standard_normal((WALKERS, D))
        settings = SamplerSettings(walkers=WALKERS, ess=10, min_draws=10**9, max_steps=2_000)
        chain = ensemble_sampler(log_p, starts, WALKERS, 3, settings)
        proposals = np.array(chain.component_proposals)
        accepts = np.array(chain.component_accepts)
        self.assertEqual(int(proposals.sum()), chain.steps * WALKERS)
        self.assertEqual(int(accepts.sum()), round(chain.accepted * chain.steps * WALKERS))
        share = proposals[0] / proposals.sum()
        self.assertLess(abs(share - 0.9), 4.0 * math.sqrt(0.9 * 0.1 / proposals.sum()), share)
        # The quarter step is accepted more often than the full one on a narrow target.
        self.assertGreater(accepts[0] / proposals[0], accepts[1] / proposals[1])

    def test_known_good_the_quarter_step_is_a_quarter_of_the_full_one(self):
        """Four walkers in one dimension whose proposals are all refused, so none moves: the
        first half (at 0 and 1) proposes along the second's difference, 2 (it is at 2 and 4), and
        the second along the first's, 1. Each proposal's displacement over ``gamma`` times that
        difference is the step factor times the jitter, so within 5% of 0.25 or of 1.0, a quarter
        step about nine proposals in ten and the full step about one in ten: the factor scales the
        difference, not the added noise or the jitter alone."""
        starts = np.array([[0.0], [1.0], [2.0], [4.0]])
        proposed = []

        def refuse_all(x):
            proposed.append(x[:, 0].copy())
            return np.zeros(len(x)) if len(proposed) == 1 else np.full(len(x), -np.inf)

        settings = SamplerSettings(walkers=4, ess=1, min_draws=10**9, max_steps=500)
        ensemble_sampler(refuse_all, starts, 4, 0, settings)
        gamma = posterior_module.DE_SCALE / math.sqrt(2.0)
        ratios = []
        for call, values in enumerate(proposed[1:]):
            moving, difference = ((0, 1), 2.0) if call % 2 == 0 else ((2, 3), 1.0)
            ratios.extend(np.abs(values - starts[list(moving), 0]) / (gamma * difference))
        ratios = np.array(ratios)
        self.assertEqual(ratios.size, 500 * 4)
        quarter, full = np.abs(ratios - 0.25) < 0.0125, np.abs(ratios - 1.0) < 0.05
        self.assertTrue(np.all(quarter | full), ratios[~(quarter | full)])
        share = float(quarter.mean())
        self.assertLess(abs(share - 0.9), 4.0 * math.sqrt(0.9 * 0.1 / ratios.size), share)

    def test_the_same_seed_gives_the_same_chain_and_resets(self):
        log_p, centre = walled_lobe(0.005, 1.0)
        starts = lobe_starts(centre, 1.0, 11)
        settings = SamplerSettings(walkers=WALKERS, ess=10, min_draws=10**9, max_steps=3_000)
        first = ensemble_sampler(log_p, starts, WALKERS, 5, settings)
        again = ensemble_sampler(log_p, starts, WALKERS, 5, settings)
        self.assertTrue(first.resets)
        np.testing.assert_array_equal(first.chain, again.chain)
        self.assertEqual(first.resets, again.resets)
        other = ensemble_sampler(log_p, starts, WALKERS, 6, settings)
        self.assertFalse(np.array_equal(first.chain, other.chain))


class TestResetsEmptyATrap(unittest.TestCase):
    """A lobe of mass 0.005 at 8 e_1, behind a wall of no density, holding 4 of the 16 starts. With
    the resets, every lobe walker is moved out in the burn-in and the retained chain holds none;
    without them, the lobe keeps walkers and the retained chain over-weights it many times."""

    def test_known_good_resets_empty_the_trap(self):
        log_p, centre = walled_lobe(0.005, 1.0)
        starts = lobe_starts(centre, 1.0, 11)
        settings = SamplerSettings(walkers=WALKERS, ess=10, min_draws=10**9, max_steps=8_000)
        with_resets = ensemble_sampler(log_p, starts, WALKERS, 5, settings)
        without = ensemble_sampler(log_p, starts, WALKERS, 5, replace(settings, reset_steps=0))
        occupancy = {
            "with": float((with_resets.chain[:, :, 0] > 4.0).mean()),
            "without": float((without.chain[:, :, 0] > 4.0).mean()),
        }
        self.assertTrue(with_resets.resets)
        self.assertEqual(without.resets, ())
        self.assertEqual(occupancy["with"], 0.0, occupancy)
        self.assertEqual(int((with_resets.chain[-1, :, 0] > 4.0).sum()), 0)
        self.assertGreater(occupancy["without"], 4 * 0.005, occupancy)
        self.assertGreaterEqual(int((without.chain[-1, :, 0] > 4.0).sum()), 1)
        lobe_walkers = {int(w) for w in np.flatnonzero(starts[:, 0] > 4.0)}
        reset_from_lobe = {e.walker for e in with_resets.resets if e.position_before[0] > 4.0}
        self.assertTrue(reset_from_lobe and reset_from_lobe <= lobe_walkers, reset_from_lobe)
        for event in with_resets.resets:
            self.assertTrue(
                event.chunk_mean_logp < event.median - reset_delta(D) or event.accepts == 0
            )


class TestResetRule(unittest.TestCase):
    """:func:`reset_walkers` on a hand-built chunk of five walkers in two dimensions, so the
    threshold is ``sqrt(2 / 2)`` = 1 below the median of the walkers' chunk means."""

    def test_known_good_the_rule_on_a_hand_built_chunk(self):
        """Chunk means 0, 0, 0, -2 and -100 (median 0): walkers 3 and 4 lie more than 1 below it
        (against their mean, -20.4, walker 4 alone would); walker 2 accepted nothing, so it is
        flagged though its mean is the median. Each is moved, in increasing order, onto an exact
        copy, position and log p, of walker 0 or 1, the two not flagged, and its event records
        where it was; walkers 0 and 1 do not move."""
        means = np.array([0.0, 0.0, 0.0, -2.0, -100.0])
        chunk = means + np.array([[-1.0], [0.0], [1.0]])
        accepts = np.array([3, 3, 0, 3, 3])
        position = np.arange(10, dtype=np.float64).reshape(5, 2)
        before = position.copy()
        current = np.array([0.5, -0.5, 0.0, -2.0, -100.0])
        events = reset_walkers(
            position, current, chunk, accepts, 500, reset_delta(2), np.random.default_rng(0)
        )
        self.assertEqual([event.walker for event in events], [2, 3, 4])
        self.assertEqual([event.accepts for event in events], [0, 3, 3])
        self.assertEqual([event.chunk_mean_logp for event in events], [0.0, -2.0, -100.0])
        for event in events:
            self.assertIn(event.source, (0, 1))
            self.assertEqual((event.step, event.median), (500, 0.0))
            self.assertEqual(event.position_before, tuple(before[event.walker]))
            np.testing.assert_array_equal(position[event.walker], before[event.source])
            self.assertEqual(current[event.walker], current[event.source])
        np.testing.assert_array_equal(position[:2], before[:2])

    def test_no_walker_is_reset_when_every_one_is_flagged(self):
        position = np.arange(8, dtype=np.float64).reshape(4, 2)
        current = np.zeros(4)
        chunk = np.zeros((3, 4))
        events = reset_walkers(
            position,
            current,
            chunk,
            np.zeros(4, dtype=np.int64),
            500,
            1.0,
            np.random.default_rng(0),
        )
        self.assertEqual(events, [])
        np.testing.assert_array_equal(position, np.arange(8, dtype=np.float64).reshape(4, 2))


class TestNoResetInTheRetainedChain(unittest.TestCase):
    """The resets end at the reset horizon, and a check stops the chain only when its burn-in
    covers the last reset."""

    def test_resets_end_at_the_horizon(self):
        settings = SamplerSettings(walkers=WALKERS, max_steps=8_000)
        self.assertEqual(settings.reset_steps, RESET_STEPS)
        self.assertEqual(settings.reset_until(), 4_000)  # the step limit's burn-in is the smaller
        self.assertEqual(replace(settings, max_steps=300_000).reset_until(), 5_000)
        self.assertEqual(replace(settings, burn_fraction=0.0).reset_until(), 0)
        log_p, centre = walled_lobe(0.005, 1.0)
        starts = lobe_starts(centre, 1.0, 11)
        short = replace(settings, ess=10, min_draws=10**9, max_steps=4_000, chunk=250)
        chain = ensemble_sampler(log_p, starts, WALKERS, 5, short)
        self.assertTrue(chain.resets)
        self.assertTrue(all(e.step <= short.reset_until() for e in chain.resets))
        self.assertTrue(all(e.step % 250 == 0 for e in chain.resets))
        self.assertGreaterEqual(chain.burn, chain.last_reset)

    def test_known_good_the_stop_waits_for_the_last_of_several_resets(self):
        """The four-dimensional Gaussian with its length rule set to 0, chunks of 250 and the
        resets until step 5,000: walkers mixing normally are reset at two chunk ends, 500 and
        1,250. The stop rule is met at 1,750, whose burn-in (875) covers the first reset but not
        the last, so the stop is withheld there and at 2,250, and the chain stops at 3,000 with no
        reset in its retained half."""
        log_p, _, _ = gaussian_target()
        starts = 0.5 + 0.02 * np.random.default_rng(3).standard_normal((WALKERS, D))
        settings = SamplerSettings(
            walkers=WALKERS, ess=10, min_draws=100, chunk=250, reset_steps=5_000, max_steps=40_000
        )
        lines = []
        with mock.patch.object(posterior_module, "MIN_CHAIN_TAUS", 0):
            chain = ensemble_sampler(log_p, starts, WALKERS, 0, settings, lines.append)
        steps = sorted({event.step for event in chain.resets})
        self.assertEqual(steps, [500, 1250])
        self.assertEqual((chain.stopped, chain.steps, chain.burn), ("converged", 3000, 1500))
        self.assertGreaterEqual(chain.burn, max(steps))
        withheld = [line.split(";")[0] for line in lines if "stop withheld" in line]
        self.assertEqual(withheld, ["posterior: 1750 steps", "posterior: 2250 steps"])

    def test_known_good_a_stop_is_withheld_until_the_burn_in_covers_the_last_reset(self):
        """An easy two-dimensional Gaussian whose stop rule (its length rule set to 0) is met at
        the first check, 1,000 steps. With every start in the bulk nothing is reset and the chain
        stops there. With one start 30 sd out, that walker is reset at step 1,000, so the check at
        1,000 (burn-in 500) withholds the stop and says so, and the chain stops at the next check,
        2,000, whose burn-in covers the reset."""

        def log_p(x):
            return -0.5 * np.sum(x**2, axis=1)

        bulk = np.random.default_rng(8).standard_normal((8, 2))
        settings = SamplerSettings(walkers=8, ess=10, min_draws=100, chunk=1000, reset_steps=1000)
        with mock.patch.object(posterior_module, "MIN_CHAIN_TAUS", 0):
            lines = []
            plain = ensemble_sampler(log_p, bulk, 8, 0, settings, lines.append)
            self.assertEqual((plain.stopped, plain.steps, plain.resets), ("converged", 1000, ()))
            self.assertFalse(any("withheld" in line for line in lines), lines)
            outlier = bulk.copy()
            outlier[3] = [30.0, 30.0]
            lines = []
            chain = ensemble_sampler(log_p, outlier, 8, 0, settings, lines.append)
        self.assertEqual([(e.step, e.walker) for e in chain.resets], [(1000, 3)])
        self.assertEqual((chain.stopped, chain.steps, chain.burn), ("converged", 2000, 1000))
        withheld = [line for line in lines if "withheld" in line]
        self.assertEqual(len(withheld), 1, lines)
        self.assertRegex(
            withheld[0],
            r"^posterior: 1000 steps; .*projected need about [0-9]+ steps; stop withheld: the "
            r"burn-in \(500 steps\) does not cover the last reset at step 1000$",
        )
        resets = [line for line in lines if " reset 1 walker" in line]
        self.assertEqual(len(resets), 1, lines)
        self.assertTrue(resets[0].startswith("posterior: 1000 steps; reset 1 walker(s) [3]"))


class TestRecords(unittest.TestCase):
    """What ``posterior.json`` records of the mixture and the resets, and the formats read."""

    def test_the_settings_record_the_mixture_and_the_resets(self):
        settings = SamplerSettings(max_steps=300_000).as_json(13)
        self.assertEqual(
            settings["de_mixture"],
            [{"probability": 0.9, "factor": 0.25}, {"probability": 0.1, "factor": 1.0}],
        )
        self.assertEqual((settings["reset_steps"], settings["reset_until_step"]), (5_000, 5_000))
        self.assertAlmostEqual(settings["reset_delta_logp"], math.sqrt(6.5))
        self.assertEqual(settings["reset_delta_rule"], "sqrt(D / 2), D the sampled coordinates")
        self.assertEqual(settings["reset_stall_steps"], 500)
        self.assertIn("median", settings["reset_rule"])
        self.assertIn("independently of the walkers' positions", settings["de_mixture_rule"])
        self.assertIs(settings["stop_requires_burn_covers_last_reset"], True)
        # the stop rule's defaults
        expected = {"min_chain_taus": 50, "rhat_max": 1.1, "ess_target": 1000, "min_draws": 200_000}
        for key, value in expected.items():
            with self.subTest(key=key):
                self.assertEqual(settings[key], value)

    def test_the_convergence_records_every_reset_and_the_caveat(self):
        log_p, centre = walled_lobe(0.005, 1.0)
        starts = lobe_starts(centre, 1.0, 11)
        settings = SamplerSettings(walkers=WALKERS, ess=10, min_draws=10**9, max_steps=3_000)
        chain = ensemble_sampler(log_p, starts, WALKERS, 5, settings)
        record = convergence_json(chain, ("x0", "x1", "x2", "x3"), 3)["resets"]
        self.assertEqual(record["count"], len(chain.resets))
        self.assertEqual(record["last_step"], chain.last_reset)
        self.assertIs(record["retained_holds_none"], True)
        self.assertEqual(record["note"], RESET_NOTE)
        self.assertIn("real mode of lower log p", record["note"])
        self.assertIn("does not mean the walker was stuck", record["note"])
        self.assertEqual(len(record["events"]), len(chain.resets))
        event, first = record["events"][0], chain.resets[0]
        self.assertEqual(
            set(event),
            {"step", "walker", "source", "chunk_mean_logp", "median", "accepts", "position_before"},
        )
        self.assertEqual(event["position_before"], list(first.position_before))
        self.assertEqual(len(event["position_before"]), D)
        components = convergence_json(chain, ("x0", "x1", "x2", "x3"), 3)["move_components"]
        self.assertEqual([c["proposals"] for c in components], list(chain.component_proposals))

    def test_format_3_is_the_version_and_format_2_accepted(self):
        self.assertEqual(FORMAT_VERSION, 3)
        self.assertEqual(READ_FORMATS, (2, 3))
        for version in (2, 3):
            refuse_format({"format_version": version}, "p.json", PosteriorError)
        for version in (1, 4, "3", True, None):
            with self.subTest(version=version):
                with self.assertRaisesRegex(PosteriorError, "not 2 or 3"):
                    refuse_format({"format_version": version}, "p.json", PosteriorError)


class TestResetSettingRefusals(unittest.TestCase):
    """``SamplerSettings.check`` refuses a ``reset_steps`` that is not a non-negative integer."""

    def test_known_bad_reset_steps_is_refused(self):
        for value in (-1, True, 1.5):
            with self.subTest(value=value):
                with self.assertRaisesRegex(
                    PosteriorError, "reset_steps must be a non-negative integer"
                ):
                    SamplerSettings(reset_steps=value).check(13)

    def test_known_good_zero_reset_steps_passes(self):
        settings = SamplerSettings(reset_steps=0)
        settings.check(13)
        self.assertEqual(settings.as_json(13)["reset_steps"], 0)


class TestKnownLimitation(unittest.TestCase):
    """A real mode, mass 0.2 but sd 1.5 (so its log p is about 3 lower at its centre than the
    bulk's), behind the wall: without resets the retained chain assigns it more than 5% of draws;
    with them its walkers are moved out in the burn-in and none returns, so the retained chain
    misses it, and the split R-hat does not show it. This is the bias the posterior's record
    states."""

    def test_known_limitation_a_real_lower_mode_behind_a_wall_is_emptied(self):
        log_p, centre = walled_lobe(0.2, 1.5)
        starts = lobe_starts(centre, 1.5, 11)
        settings = SamplerSettings(walkers=WALKERS, ess=10, min_draws=10**9, max_steps=8_000)
        with_resets = ensemble_sampler(log_p, starts, WALKERS, 5, settings)
        without = ensemble_sampler(log_p, starts, WALKERS, 5, replace(settings, reset_steps=0))
        emptied = float((with_resets.chain[:, :, 0] > 4.0).mean())
        kept = float((without.chain[:, :, 0] > 4.0).mean())
        self.assertEqual(emptied, 0.0)
        self.assertGreater(kept, 0.05)
        self.assertLess(float(np.nanmax(with_resets.rhat)), 1.2)


if __name__ == "__main__":
    unittest.main()
