"""The sampler's step-size adaptation, its burn-in resets and their checks, on targets with known
answers.

Each target is a plain vectorised log density (no emulator, no region), small enough to run in a
few seconds:

* the retained chain's distribution (each coordinate's mean, variance and CDF at three quantiles,
  within 5 standard errors from the bench's own ``tau``) on a 12-D box whose step is adapted below
  the full one and on a correlated four-dimensional Gaussian where a walker is reset, and the
  control: a chain that keeps its adaptation window fails it;
* the adaptation: the rule by hand (each update's step, its bounds), the factor a refused-everything
  target drives to its lower bound by the hand-computed updates and freezes at the window's end, the
  retained acceptance near the target on a bounded box whose full step overshoots, the full step
  kept on a Gaussian it suits, and no adaptation with ``adapt_steps`` 0;
* a trap (a lobe of mass 0.005 behind a wall of no density, holding 4 of 16 starts) that the
  resets empty with no small-step component, where without them its walkers stay;
* the reset rule on a hand-built chunk, the cap on a chunk's resets (fewer than half the walkers)
  and a skipped chunk reported;
* the settling: the resets and the adaptation end at their horizons, and a stop the stop rule
  allows withheld, with its progress line saying so, until the retained steps begin five ``tau``
  after the last reset or adaptation update (the control: without the rule the chain stops
  earlier, nearer that step); a chain that meets every other condition at the step limit but is
  not settled is not converged;
* the mode-loss check by hand, and on the known limitation: a real mode of lower log p behind a
  wall emptied by a reset after the first chunk, which the split R-hat does not show and the check
  flags, while a mode the retained chain keeps is not flagged though one of its walkers is reset;
* the progress line's limiting coordinate and its ``tau`` without the walker contributing most;
* the records: the settings, the adaptation, every reset, the check and the settling in
  ``posterior.json``'s ``convergence``, format 4 written and formats 2 and 3 accepted.
"""

import math
import os
import sys
import unittest
from dataclasses import replace
from unittest import mock

import numpy as np
from scipy import stats

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.posterior as posterior_module  # noqa: E402
from mimic_bench.posterior import (  # noqa: E402
    ACCEPT_TARGET,
    ADAPT_FACTOR_BOUNDS,
    ADAPT_GAIN,
    ADAPT_INTERVAL,
    FORMAT_VERSION,
    READ_FORMATS,
    RESET_NOTE,
    SETTLE_TAUS,
    PosteriorError,
    Reset,
    SamplerSettings,
    SkippedResets,
    adapted_factor,
    autocorrelation,
    convergence_json,
    ensemble_sampler,
    limiting,
    mode_loss,
    progress_line,
    refuse_format,
    reset_delta,
    reset_walkers,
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


def gaussian_starts():
    return 0.5 + 0.02 * np.random.default_rng(3).standard_normal((WALKERS, D))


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


def lobe_starts(centre, sd, seed, in_lobe=4):
    """16 starts, ``in_lobe`` of them in the lobe, the rest in the bulk, each side of the wall."""
    rng = np.random.default_rng(seed)
    starts = rng.standard_normal((WALKERS, D))
    starts[:, 0] = np.minimum(starts[:, 0], 2.4)
    lobe = rng.permutation(WALKERS)[:in_lobe]
    starts[lobe] = centre + sd * rng.standard_normal((lobe.size, D))
    starts[lobe, 0] = np.maximum(starts[lobe, 0], 5.6)
    return starts


def flat_box(x):
    return np.where(np.all((x >= 0.0) & (x <= 1.0), axis=1), 0.0, -np.inf)


def lobe_share(chain):
    return float((chain.chain[:, :, 0] > 4.0).mean())


def series_of(chain, mean, var, quantiles):
    """Per coordinate of ``chain`` (steps, walkers, coordinates), the series whose means are its
    mean, its variance about the true ``mean`` and its CDF at the true 5%, 50% and 95% quantiles,
    each with its true value."""
    for d in range(chain.shape[2]):
        y = chain[:, :, d]
        yield y, mean[d]
        yield (y - mean[d]) ** 2, var[d]
        for p, q in zip((0.05, 0.5, 0.95), quantiles[d], strict=True):
            yield (y <= q).astype(np.float64), p


def z_scores(chain, mean, var, quantiles, errors=None):
    """Each series' mean less its true value over its standard error, ``sd sqrt(tau / draws)``
    with the bench's ``tau`` (:func:`series_of`), or over ``errors`` when given; and the errors."""
    draws = chain.shape[0] * chain.shape[1]
    pairs = list(series_of(chain, mean, var, quantiles))
    if errors is None:
        taus = [float(autocorrelation(series).tau[0]) for series, _ in pairs]
        errors = [
            series.std() * math.sqrt(tau / draws)
            for (series, _), tau in zip(pairs, taus, strict=True)
        ]
    z = [
        (series.mean() - target) / error
        for (series, target), error in zip(pairs, errors, strict=True)
    ]
    return np.abs(np.array(z)), errors


class TestRetainedDistribution(unittest.TestCase):
    """Every retained draw comes from one fixed symmetric kernel after the adaptation and the
    resets, so the retained chain has the target's distribution: each coordinate's mean, variance
    and CDF at its 5%, 50% and 95% quantiles lie within 5 standard errors of the truth, the errors
    from the bench's ``tau`` (itself uncertain by about a fifth at the 80 or so ``tau`` retained),
    on a target whose step is adapted below the full one and on one where a walker is reset; the
    control: a chain that keeps the adaptation window and its start fails the same check, judged
    by the errors of a valid chain of the same length."""

    def test_known_good_a_box_whose_step_is_adapted(self):
        """A flat 12-D unit box (48 walkers, 12,000 steps), whose full step is accepted about a
        tenth of the time: the factor falls below 0.9; each coordinate is uniform."""
        starts = np.random.default_rng(1).random((48, 12))
        settings = SamplerSettings(walkers=48, ess=10, min_draws=10**9, max_steps=12_000)
        chain = ensemble_sampler(flat_box, starts, 48, 1, settings)
        self.assertLess(chain.step_factor, 0.9)
        z, _ = z_scores(chain.chain, [0.5] * 12, [1 / 12] * 12, [[0.05, 0.5, 0.95]] * 12)
        self.assertLess(z.max(), 5.0, z.round(2))

    def test_known_good_a_gaussian_with_a_reset_and_the_bad_control(self):
        """The correlated four-dimensional Gaussian, its 16 starts displaced by 0.3 in the first
        coordinate (30 sd along its narrowest direction), 12,000 steps: a walker is reset, and
        each eigen-direction is N(0, sd^2). The control keeps every step of 6,000 from the start,
        the adaptation running to step 3,000 (the burn-in made 0, the window held there): its
        largest deviation, against the valid chain's errors, exceeds 5."""
        log_p, rotation, sds = gaussian_target()
        starts = gaussian_starts()
        starts[:, 0] += 0.3
        quantiles = [[stats.norm.ppf(p) * sd for p in (0.05, 0.5, 0.95)] for sd in sds]
        settings = SamplerSettings(walkers=WALKERS, ess=10, min_draws=10**9, max_steps=12_000)
        chain = ensemble_sampler(log_p, starts, WALKERS, 0, settings)
        self.assertTrue(chain.resets)
        z, errors = z_scores((chain.chain - 0.5) @ rotation, [0.0] * D, sds**2, quantiles)
        self.assertLess(z.max(), 5.0, z.round(2))
        kept = replace(settings, max_steps=6_000, burn_fraction=0.0, reset_steps=0)
        with mock.patch.object(SamplerSettings, "adapt_until", lambda self: 3_000):
            early = ensemble_sampler(log_p, starts, WALKERS, 0, kept)
        self.assertEqual((early.adapted_at, early.chain.shape[0]), (3_000, chain.chain.shape[0]))
        bad, _ = z_scores((early.chain - 0.5) @ rotation, [0.0] * D, sds**2, quantiles, errors)
        self.assertGreater(bad.max(), 5.0, bad.round(2))


class TestAdaptation(unittest.TestCase):
    """The step factor's adaptation (:data:`posterior.ADAPT_RULE`): ``log f`` gains
    ``2 / sqrt(k) x (a - 0.2)`` at the k-th update, within [1e-3, 1], every 50 steps up to the
    window's end, then is frozen."""

    def test_the_rule_and_its_target(self):
        self.assertEqual((ACCEPT_TARGET, ADAPT_GAIN, ADAPT_INTERVAL), (0.2, 2.0, 50))
        self.assertEqual(ADAPT_FACTOR_BOUNDS, (1e-3, 1.0))

    def test_known_good_each_update_by_hand(self):
        low = math.log(1e-3)
        rows = (
            # (log f, acceptance, update, expected log f)
            (0.0, 0.1, 4, -0.1),  # 2 / 2 x (0.1 - 0.2)
            (-1.0, 0.45, 1, -0.5),  # 2 / 1 x 0.25
            (0.0, 0.2, 9, 0.0),  # at the target: unchanged
            (0.0, 0.9, 1, 0.0),  # above the upper bound: the full step
            (low, 0.0, 1, low),  # below the lower bound: kept at it
        )
        for log_factor, acceptance, update, expected in rows:
            with self.subTest(row=(log_factor, acceptance, update)):
                self.assertAlmostEqual(
                    adapted_factor(log_factor, acceptance, update), expected, places=12
                )

    def test_known_good_a_refused_target_freezes_the_hand_computed_factor(self):
        """Four walkers in one dimension whose every proposal is refused, so none moves and every
        interval's acceptance is 0: the window ends at step 400 (``adapt_steps``), so 8 updates,
        each adding ``2 / sqrt(k) x -0.2``; the factor is ``exp`` of their sum and each proposal's
        displacement over ``gamma`` times its pair's difference is that factor times the jitter
        (within 5%) from step 400 on, and the full step before the first update."""
        starts = np.array([[0.0], [1.0], [2.0], [4.0]])
        proposed = []

        def refuse_all(x):
            proposed.append(x[:, 0].copy())
            return np.zeros(len(x)) if len(proposed) == 1 else np.full(len(x), -np.inf)

        settings = SamplerSettings(
            walkers=4, ess=1, min_draws=10**9, max_steps=1_000, adapt_steps=400, reset_steps=0
        )
        chain = ensemble_sampler(refuse_all, starts, 4, 0, settings)
        expected = math.exp(sum(-0.4 / math.sqrt(k) for k in range(1, 9)))
        self.assertAlmostEqual(chain.step_factor, expected, places=12)
        self.assertEqual(chain.adapted_at, 400)
        gamma = posterior_module.DE_SCALE / math.sqrt(2.0)
        ratios = []
        for call, values in enumerate(proposed[1:]):
            moving, difference = ((0, 1), 2.0) if call % 2 == 0 else ((2, 3), 1.0)
            ratios.append(np.abs(values - starts[list(moving), 0]) / (gamma * difference))
        ratios = np.array(ratios).reshape(1_000, -1)  # two calls of two walkers per step
        np.testing.assert_allclose(ratios[:ADAPT_INTERVAL], 1.0, rtol=0.05)
        np.testing.assert_allclose(ratios[400:], expected, rtol=0.05)

    def test_known_good_the_acceptance_is_steered_to_the_target(self):
        """A flat 14-D unit box, whose full step leaves the box most of the time (accepted about
        a tenth of the time): the factor falls below 0.9 and the retained acceptance lies within
        0.03 of 0.2; on the four-dimensional Gaussian, whose full step is accepted about 0.3 of the
        time, the factor stays at the full step; with ``adapt_steps`` 0 nothing is adapted."""
        starts = np.random.default_rng(0).random((56, 14))
        box = ensemble_sampler(
            flat_box, starts, 56, 0, SamplerSettings(min_draws=1, max_steps=8_000)
        )
        self.assertLess(box.step_factor, 0.9)
        self.assertLess(abs(box.retained_acceptance - ACCEPT_TARGET), 0.03, box.retained_acceptance)
        log_p, _, _ = gaussian_target()
        settings = SamplerSettings(walkers=WALKERS, ess=10, min_draws=10**9, max_steps=8_000)
        gaussian = ensemble_sampler(log_p, gaussian_starts(), WALKERS, 0, settings)
        self.assertEqual(gaussian.step_factor, 1.0)
        self.assertGreater(gaussian.retained_acceptance, ACCEPT_TARGET)
        fixed = ensemble_sampler(
            log_p, gaussian_starts(), WALKERS, 0, replace(settings, adapt_steps=0)
        )
        self.assertEqual((fixed.step_factor, fixed.adapted_at), (1.0, 0))


class TestResetsEmptyATrap(unittest.TestCase):
    """A lobe of mass 0.005 at 8 e_1, behind a wall of no density, holding 4 of the 16 starts: the
    resets, with the adapted step and no small-step component, move every lobe walker out in the
    burn-in on each of eight seeds, and the retained chain holds none of it; without them, the lobe
    keeps walkers and the retained chain over-weights it many times."""

    def test_known_good_resets_empty_the_trap(self):
        log_p, centre = walled_lobe(0.005, 1.0)
        starts = lobe_starts(centre, 1.0, 11)
        settings = SamplerSettings(walkers=WALKERS, ess=10, min_draws=10**9, max_steps=8_000)
        for seed in range(5, 13):
            with self.subTest(seed=seed):
                chain = ensemble_sampler(log_p, starts, WALKERS, seed, settings)
                self.assertEqual(lobe_share(chain), 0.0)
                self.assertTrue(any(e.position_before[0] > 4.0 for e in chain.resets))
                for event in chain.resets:
                    self.assertTrue(
                        event.chunk_mean_logp < event.median - reset_delta(D) or event.accepts == 0
                    )
        without = ensemble_sampler(log_p, starts, WALKERS, 5, replace(settings, reset_steps=0))
        self.assertEqual(without.resets, ())
        self.assertGreater(lobe_share(without), 4 * 0.005)


class TestResetRule(unittest.TestCase):
    """:func:`reset_walkers` on hand-built chunks in two dimensions, so the threshold is
    ``sqrt(2 / 2)`` = 1 below the median of the walkers' chunk means."""

    def test_known_good_the_rule_on_a_hand_built_chunk(self):
        """Chunk means 0, 0, 0, 0, -2 and -100 over six walkers (median 0): walkers 4 and 5 lie
        more than 1 below it; walker 3 accepted nothing, so it is flagged though its mean is the
        median. Three flagged of six is half, so the same chunk resets none; with a seventh
        healthy walker, each flagged one is moved, in increasing order, onto an exact copy,
        position and log p, of a walker not flagged, and its event records where it was and its
        log p there."""
        means = np.array([0.0, 0.0, 0.0, 0.0, -2.0, -100.0, 0.0])
        chunk = means + np.array([[-1.0], [0.0], [1.0]])
        accepts = np.array([3, 3, 3, 0, 3, 3, 3])
        current = np.array([0.5, -0.5, 0.0, 0.0, -2.0, -100.0, 0.2])
        position = np.arange(14, dtype=np.float64).reshape(7, 2)
        rng = np.random.default_rng(0)
        half = reset_walkers(
            position[:6].copy(), current[:6].copy(), chunk[:, :6], accepts[:6], 500, 1.0, rng
        )
        self.assertEqual(half, ([], 3))
        before = position.copy()
        events, flagged = reset_walkers(position, current, chunk, accepts, 500, 1.0, rng)
        self.assertEqual(flagged, 3)
        self.assertEqual([event.walker for event in events], [3, 4, 5])
        self.assertEqual([event.logp_before for event in events], [0.0, -2.0, -100.0])
        for event in events:
            self.assertIn(event.source, (0, 1, 2, 6))
            self.assertEqual((event.step, event.median), (500, 0.0))
            self.assertEqual(event.position_before, tuple(before[event.walker]))
            np.testing.assert_array_equal(position[event.walker], before[event.source])
            self.assertEqual(current[event.walker], current[event.source])

    def test_known_good_a_chunk_resets_fewer_than_half_the_walkers(self):
        """Of ``walkers``, the first ``flagged`` accept nothing: reset when fewer than half,
        skipped at half or more."""
        for walkers, flagged, reset in ((5, 2, 2), (5, 3, 0), (4, 2, 0), (4, 1, 1), (4, 4, 0)):
            with self.subTest(walkers=walkers, flagged=flagged):
                accepts = np.where(np.arange(walkers) < flagged, 0, 5)
                events, count = reset_walkers(
                    np.arange(2.0 * walkers).reshape(walkers, 2),
                    np.zeros(walkers),
                    np.zeros((3, walkers)),
                    accepts,
                    500,
                    1.0,
                    np.random.default_rng(0),
                )
                self.assertEqual((len(events), count), (reset, flagged))

    def test_a_skipped_chunk_is_recorded_and_reported(self):
        """Four walkers whose every proposal is refused accept nothing, so all four are flagged
        at the chunk's end: none is reset, the chunk is recorded as skipped and a warning
        printed."""
        lines = []
        calls = []

        def refuse_all(x):
            calls.append(1)
            return np.zeros(len(x)) if len(calls) == 1 else np.full(len(x), -np.inf)

        settings = SamplerSettings(walkers=4, ess=1, min_draws=10**9, max_steps=1_000)
        starts = np.array([[0.0], [1.0], [2.0], [4.0]])
        chain = ensemble_sampler(refuse_all, starts, 4, 0, settings, lines.append)
        self.assertEqual((chain.resets, chain.skipped), ((), (SkippedResets(500, 4),)))
        warnings = [line for line in lines if "warning" in line]
        self.assertEqual(
            warnings,
            [
                "posterior: 500 steps; warning: 4 of 4 walkers flagged for reset, half or more, "
                "so none is reset"
            ],
        )


class TestSettling(unittest.TestCase):
    """The resets and the adaptation end at their horizons, and a check stops the chain only when
    its retained steps begin :data:`SETTLE_TAUS` ``tau`` after the last reset or adaptation
    update."""

    def test_the_horizons(self):
        settings = SamplerSettings(walkers=WALKERS, max_steps=8_000)
        self.assertEqual((settings.reset_until(), settings.adapt_until()), (4_000, 4_000))
        wide = replace(settings, max_steps=300_000)
        self.assertEqual((wide.reset_until(), wide.adapt_until()), (5_000, 5_000))
        none = replace(settings, burn_fraction=0.0)
        self.assertEqual((none.reset_until(), none.adapt_until()), (0, 0))
        log_p, centre = walled_lobe(0.005, 1.0)
        short = replace(settings, ess=10, min_draws=10**9, max_steps=4_000, chunk=250)
        chain = ensemble_sampler(log_p, lobe_starts(centre, 1.0, 11), WALKERS, 5, short)
        self.assertTrue(chain.resets)
        self.assertTrue(all(e.step <= 2_000 and e.step % 250 == 0 for e in chain.resets))
        self.assertEqual(chain.adapted_at, 2_000)

    def test_known_good_a_stop_is_withheld_until_the_chain_settles(self):
        """The four-dimensional Gaussian with its length rule set to 0, the resets and the
        adaptation until step 1,000: the stop rule is met at a check whose retained steps begin
        fewer than five ``tau`` after the last change, so the stop is withheld there, and the line
        says so; the chain stops later, settled. Without the settling rule (``SETTLE_TAUS`` 0, the
        control) it stops at that earlier check."""
        log_p, _, _ = gaussian_target()
        settings = SamplerSettings(
            walkers=WALKERS, ess=10, min_draws=100, reset_steps=1_000, adapt_steps=1_000
        )
        lines = []
        with mock.patch.object(posterior_module, "MIN_CHAIN_TAUS", 0):
            chain = ensemble_sampler(log_p, gaussian_starts(), WALKERS, 0, settings, lines.append)
            with mock.patch.object(posterior_module, "SETTLE_TAUS", 0):
                early = ensemble_sampler(log_p, gaussian_starts(), WALKERS, 0, settings)
        self.assertEqual(chain.stopped, "converged")
        self.assertTrue(chain.settled)
        self.assertGreaterEqual(chain.settle_taus, SETTLE_TAUS)
        withheld = [line for line in lines if "stop withheld" in line]
        self.assertTrue(withheld, lines)
        self.assertRegex(
            withheld[0],
            r"; stop withheld: the retained steps begin at step [0-9]+, fewer than 5 tau after "
            r"the last reset or adaptation update at step 1000$",
        )
        self.assertEqual(early.stopped, "converged")
        self.assertLess(early.steps, chain.steps)
        self.assertLess(early.settle_taus, SETTLE_TAUS)

    def test_known_bad_an_unsettled_chain_at_the_step_limit_is_not_converged(self):
        """A two-dimensional Gaussian whose stop rule (its length rule set to 0) is met at once,
        stopped at 1,000 steps: the adaptation's window is the limit's burn-in, so its retained
        steps begin at the last update; it is not converged, and the report says why."""

        def log_p(x):
            return -0.5 * np.sum(x**2, axis=1)

        starts = np.random.default_rng(8).standard_normal((8, 2))
        settings = SamplerSettings(walkers=8, ess=10, min_draws=100, max_steps=1_000)
        with mock.patch.object(posterior_module, "MIN_CHAIN_TAUS", 0):
            chain = ensemble_sampler(log_p, starts, 8, 0, settings)
        self.assertEqual((chain.shortfalls, chain.draws_short), ((), False))
        self.assertEqual((chain.adapted_at, chain.burn, chain.settle_taus), (500, 500, 0.0))
        self.assertEqual((chain.stopped, chain.converged), ("max_steps", False))
        record = convergence_json(chain, ("x", "y"))["settled"]
        self.assertEqual(
            record, {"last_change_step": 500, "taus": 0.0, "required_taus": 5, "met": False}
        )


class TestModeLoss(unittest.TestCase):
    """The mode-loss check (:data:`posterior.MODE_LOSS_RULE`)."""

    def test_known_good_and_bad_by_hand(self):
        """Retained draws N(0, I) in four dimensions, 16 walkers of 2,000 steps (so the
        standardised metric is close to the unit one): a reset after the first chunk from 8 e_1,
        far from every draw, is flagged; one from the origin is not; one from 8 e_1 in the first
        chunk is not (the check cannot see the first chunk). Each logp_quantile is the fraction
        of the draws' log p below the reset's, counted here."""
        rng = np.random.default_rng(0)
        chain = rng.standard_normal((2_000, WALKERS, D))
        log_prob = -0.5 * np.sum(chain**2, axis=2)
        far, origin = (8.0, 0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 0.0)
        resets = [
            Reset(1_000, 2, 0, -9.0, -2.0, 0, far, -32.0),
            Reset(1_000, 3, 0, -9.0, -2.0, 0, origin, 0.0),
            Reset(500, 4, 0, -9.0, -2.0, 0, far, -32.0),
        ]
        checks = mode_loss(chain, log_prob, resets, 500, 1).checks
        self.assertEqual([c.flagged for c in checks], [True, False, False])
        self.assertGreater(checks[0].distance, 4.0)
        self.assertLess(checks[0].radius, 2.0)
        self.assertLess(checks[1].distance, checks[1].radius)
        self.assertEqual(checks[0].logp_quantile, 0.0)
        self.assertEqual(checks[1].logp_quantile, float(np.mean(log_prob < 0.0)))

    def test_known_limitation_an_emptied_mode_is_flagged_not_shown_by_rhat(self):
        """A real mode of mass 0.1 and sd 1.5 behind the wall (its log p about 3 below the bulk's
        at its centre), one start in it: its walker is reset after the first chunk and none
        returns, so the retained chain misses a tenth of the mass, the split R-hat does not show
        it, and the mode-loss check flags each such reset. The control: a mode of mass 0.2 with
        four starts keeps its share though one of its walkers is reset after the first chunk, and
        nothing is flagged."""
        settings = SamplerSettings(walkers=WALKERS, ess=10, min_draws=10**9, max_steps=8_000)
        log_p, centre = walled_lobe(0.1, 1.5)
        lost = ensemble_sampler(
            log_p, lobe_starts(centre, 1.5, 11, in_lobe=1), WALKERS, 0, settings
        )
        self.assertEqual(lobe_share(lost), 0.0)
        self.assertLess(float(np.nanmax(lost.rhat)), 1.2)
        from_lobe = [e for e in lost.resets if e.position_before[0] > 4.0 and e.step > 500]
        self.assertTrue(from_lobe, lost.resets)
        flagged = {(c.step, c.walker) for c in lost.mode_loss.flagged}
        self.assertEqual(flagged, {(e.step, e.walker) for e in from_lobe})
        log_p, centre = walled_lobe(0.2, 1.5)
        kept = ensemble_sampler(log_p, lobe_starts(centre, 1.5, 11), WALKERS, 0, settings)
        self.assertGreater(lobe_share(kept), 0.1)
        self.assertTrue([e for e in kept.resets if e.position_before[0] > 4.0 and e.step > 500])
        self.assertEqual(kept.mode_loss.flagged, ())


class TestProgress(unittest.TestCase):
    """Each check names the coordinate of the largest ``tau`` and that ``tau`` without the walker
    contributing most to it."""

    def test_known_good_one_walkers_excursion_is_named(self):
        """Eight AR(1) walkers (rho 0.5, tau 3) in two coordinates, 4,000 steps; walker 5's second
        coordinate also carries a slow excursion (a sine of period 2,000 steps, amplitude 3 sd):
        the limiting coordinate is the second, the walker of the largest contribution 5, and its
        ``tau`` without walker 5 is below a fifth of the ensemble's; the line names them."""
        rng = np.random.default_rng(4)
        noise = rng.standard_normal((4_000, 8, 2))
        chain = np.empty_like(noise)
        chain[0] = noise[0]
        for t in range(1, 4_000):
            chain[t] = 0.5 * chain[t - 1] + math.sqrt(0.75) * noise[t]
        chain[:, 5, 1] += 3.0 * np.sin(2.0 * math.pi * np.arange(4_000) / 2_000)
        correlation = autocorrelation(chain)
        worst = limiting(chain, correlation)
        self.assertEqual((worst.index, worst.walker), (1, 5))
        self.assertLess(worst.tau_without, worst.tau / 5.0, worst)
        line = progress_line(8_000, correlation, 4_000, 9_000, worst=worst, names=("a", "b"))
        self.assertIn(
            f"largest tau {worst.tau:.4g} (b; {worst.tau_without:.4g} without walker 5)", line
        )

    def test_the_sampler_names_the_coordinate(self):
        log_p, _, _ = gaussian_target()
        settings = SamplerSettings(walkers=WALKERS, ess=10, min_draws=10**9, max_steps=1_000)
        lines = []
        names = ("w", "x", "y", "z")
        ensemble_sampler(log_p, gaussian_starts(), WALKERS, 0, settings, lines.append, names)
        checks = [line for line in lines if "largest tau" in line]
        self.assertTrue(checks)
        self.assertTrue(all(any(f"({n}; " in line for n in names) for line in checks), checks)


class TestRecords(unittest.TestCase):
    """What ``posterior.json`` records of the adaptation, the resets and the settling, and the
    formats read."""

    def test_the_settings(self):
        settings = SamplerSettings(max_steps=300_000).as_json(13)
        expected = {
            "accept_target": 0.2,
            "adapt_steps": 5_000,
            "adapt_until_step": 5_000,
            "adapt_interval": 50,
            "adapt_gain": 2.0,
            "adapt_factor_bounds": [1e-3, 1.0],
            "settle_taus": 5,
            "reset_steps": 5_000,
            "reset_until_step": 5_000,
            "reset_delta_rule": "sqrt(D / 2), D the sampled coordinates",
            "reset_stall_steps": 500,
            "min_chain_taus": 50,
            "rhat_max": 1.1,
            "ess_target": 1000,
            "min_draws": 200_000,
        }
        for key, value in expected.items():
            with self.subTest(key=key):
                self.assertEqual(settings[key], value)
        self.assertAlmostEqual(settings["reset_delta_logp"], math.sqrt(6.5))
        self.assertIn("frozen", settings["adapt_rule"])
        self.assertIn("half the walkers or more resets none", settings["reset_rule"])
        self.assertNotIn("de_mixture", settings)

    def test_the_convergence_records_the_adaptation_resets_check_and_settling(self):
        log_p, centre = walled_lobe(0.1, 1.5)
        settings = SamplerSettings(walkers=WALKERS, ess=10, min_draws=10**9, max_steps=8_000)
        chain = ensemble_sampler(
            log_p, lobe_starts(centre, 1.5, 11, in_lobe=1), WALKERS, 0, settings
        )
        record = convergence_json(chain, ("x0", "x1", "x2", "x3"), 3)
        self.assertEqual(
            record["adaptation"],
            {
                "step_factor": chain.step_factor,
                "last_update_step": 4_000,
                "retained_acceptance": chain.retained_acceptance,
            },
        )
        resets = record["resets"]
        self.assertEqual(
            (resets["count"], resets["last_step"]), (len(chain.resets), chain.last_reset)
        )
        self.assertEqual(resets["note"], RESET_NOTE)
        self.assertEqual(resets["skipped"], [])
        self.assertNotIn("retained_holds_none", resets)
        event = resets["events"][0]
        self.assertEqual(
            set(event),
            {"step", "walker", "source", "chunk_mean_logp", "median", "accepts", "position_before",
             "logp_before"},
        )  # fmt: skip
        check = resets["mode_loss"]
        self.assertEqual(check["flagged"], len(chain.mode_loss.flagged))
        self.assertEqual(len(check["checks"]), len(chain.resets))
        self.assertEqual(
            set(check["checks"][0]),
            {"step", "walker", "distance", "radius", "logp_quantile", "flagged"},
        )
        self.assertEqual(record["settled"]["met"], chain.settled)
        self.assertEqual(record["settled"]["last_change_step"], max(4_000, chain.last_reset))

    def test_format_4_is_the_version_and_formats_2_and_3_accepted(self):
        self.assertEqual(FORMAT_VERSION, 4)
        self.assertEqual(READ_FORMATS, (2, 3, 4))
        for version in (2, 3, 4):
            refuse_format({"format_version": version}, "p.json", PosteriorError)
        for version in (1, 5, "4", True, None):
            with self.subTest(version=version):
                with self.assertRaisesRegex(PosteriorError, "not 2 or 3 or 4"):
                    refuse_format({"format_version": version}, "p.json", PosteriorError)


class TestHorizonSettingRefusals(unittest.TestCase):
    """``SamplerSettings.check`` refuses a reset or adaptation horizon that is not a non-negative
    integer, and takes 0 (none)."""

    def test_known_bad_and_good_horizons(self):
        for key in ("reset_steps", "adapt_steps"):
            for value in (-1, True, 1.5):
                with self.subTest(key=key, value=value):
                    with self.assertRaisesRegex(
                        PosteriorError, f"{key} must be a non-negative integer"
                    ):
                        SamplerSettings(**{key: value}).check(13)
            SamplerSettings(**{key: 0}).check(13)


if __name__ == "__main__":
    unittest.main()
