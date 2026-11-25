"""The posterior: likelihood, prior, stretch sampler, effective sample size, summaries, command.

The functions are shown on test_region's synthetic emulators (:class:`test_region.FakeEmulator`,
exact means and variances) over test_target_kinds' analytic fixture spec (searched Alpha, log on
[0.02, 0.2], and Gamma, linear on [0, 0.6]; SubSteps a range [10, 50]; the inert coordinate):

* the likelihood at test_region's hand-worked point, every term worked out, the weight on the
  chi^2 term only, and its jump where the nearest training run changes;
* the prior inside and outside the region and the box, over the whole box for an empty region, and
  one prediction per point shared with the likelihood;
* the ESS estimator on AR(1) chains against tau = (1 + rho) / (1 - rho), and a short chain
  reported as a shortfall;
* the sampler on a correlated two-dimensional Gaussian likelihood (an exact emulator, no region
  restriction): the mean, the 68% and 90% intervals and the correlation within Monte Carlo
  tolerances, and each marginal by a Kolmogorov-Smirnov test;
* the prior's restriction on a likelihood whose mass straddles a disc region's edge, and a flat
  likelihood on a box region, whose intervals are the box's;
* :func:`summarise`'s truth ``q`` and split-half verdict, its mode, pairs and histograms, and
  :func:`classify` both ways for each flag;
* the starts (too few distinct ones refused) and ``region --posterior`` on test_validation's
  fixture store: its files, identities, settings, seeds, shortfall and truth, and its refusals.
"""

import contextlib
import io
import json
import math
import os
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np
from scipy import stats

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.cli as cli  # noqa: E402
import mimic_bench.region as region_module  # noqa: E402
import test_region  # noqa: E402
from common import assert_approx  # noqa: E402
from mimic_bench.component_contracts import ObservedColumn  # noqa: E402
from mimic_bench.fit_definition import CheckDefinition, FitDefinition, FitStatistic  # noqa: E402
from mimic_bench.posterior import (  # noqa: E402
    ABOVE,
    AGREE,
    BELOW,
    EMPTY_PRIOR,
    INSIDE,
    POSTERIOR_JSON,
    POSTERIOR_NPZ,
    SPLIT,
    Draws,
    Interval,
    LogPosterior,
    ParameterSummary,
    PosteriorError,
    SamplerSettings,
    Summary,
    _terms,
    autocorrelation,
    choose_starts,
    classify,
    column_weights,
    default_split_bounds,
    log_likelihood,
    log_prior,
    prior_region,
    shortfalls,
    stretch_sampler,
    summarise,
)
from mimic_bench.provenance import sha256_bytes  # noqa: E402
from mimic_bench.region import (  # noqa: E402
    REGION_JSON,
    REGIONS,
    NoiseLookup,
    implausibility,
    region,
    usable_columns,
)
from test_region import (  # noqa: E402
    C0,
    C1,
    C2,
    HAND_V,
    HAND_X,
    POINT,
    RADIUS,
    U_SUBSTEPS_20,
    AnalyticCase,
    FakeEmulator,
    RegionCommandCase,
    column,
    disc_mean,
    training,
)

FLOOR = 1e-10
"""Every synthetic training run's noise variance: S = 1 + 1e-10 when var_emu is 1."""


def weighted_fit(spec, statistics, cut=3.0) -> FitDefinition:
    """A fit definition built directly: ``statistics`` is ``[(name, weight, sigma_disc, [(column,
    z, sigma_obs), ...]), ...]``."""
    entries = tuple(
        FitStatistic(
            name,
            weight,
            sigma_disc,
            None,
            tuple(c.label for c, _, _ in observed),
            tuple(ObservedColumn(c, z, sigma, {}, None) for c, z, sigma in observed),
            (),
        )
        for name, weight, sigma_disc, observed in statistics
    )
    return FitDefinition(Path("fit.yaml"), "direct", entries, cut, "d" * 64, {}, spec)


def full(unit) -> np.ndarray:
    """Searched unit points with u_SubSteps at SubSteps 20's value and u_Inert 0.25."""
    unit = np.atleast_2d(np.asarray(unit, dtype=np.float64))
    n = unit.shape[0]
    return np.column_stack([unit, np.full(n, U_SUBSTEPS_20), np.full(n, 0.25)])


# The likelihood.


class TestLogLikelihood(AnalyticCase):
    """test_region's hand-worked point: residuals E - z of (1, 2, 1) and S of (0.15, 0.33, 0.20)
    in c0, c1 (statistic s) and c2 (statistic t); weights 2 for s, 0.5 for t::

        chi^2 = 1 / 0.15 = 6.666667, 4 / 0.33 = 12.121212, 1 / 0.20 = 5
        log L = -1/2 [2 (6.666667 + 12.121212) + 0.5 x 5 + ln 0.15 + ln 0.33 + ln 0.20]
              = -1/2 [37.575758 + 2.5 - 1.897120 - 1.108663 - 1.609438] = -17.730268
    """

    EXPECTED = -0.5 * (
        2 * (1 / 0.15 + 4 / 0.33) + 0.5 * 5 + math.log(0.15) + math.log(0.33) + math.log(0.20)
    )

    def setUp(self):
        super().setUp()
        self.emulator = FakeEmulator(
            self.inputs,
            [C0, C1, C2],
            lambda X: np.tile([1.0, 2.5, 3.0], (X.shape[0], 1)),
            [0.05, 0.04, 0.10],
            [0.01, 0.0, 0.05],
        )
        self.training = training(self.inputs, HAND_X, np.asarray(HAND_V)[:, :3], [C0, C1, C2])

    def fit_of(self, weight_s=2.0, weight_t=0.5):
        s = [(C0, 0.0, 0.1), (C1, 0.5, 0.3)]
        t = [(C2, 2.0, 0.2)]
        return weighted_fit(self.spec, [("s", weight_s, 0.2, s), ("t", weight_t, 0.0, t)])

    def test_known_good_every_term(self):
        assert_approx(self.EXPECTED, -17.730268, rel_tol=1e-7)
        value = log_likelihood(self.emulator, self.training, self.fit_of(), [POINT])
        assert_approx(value[0], self.EXPECTED, rel_tol=1e-12)

    def test_known_bad_the_weight_multiplies_the_chi2_term_only(self):
        """Doubling s's weight (2 to 4) moves log L by -1/2 x 2 x (6.666667 + 12.121212) =
        -18.787879 exactly; weighting ln S as well would move it by a further -1/2 x 2 x (ln 0.15
        + ln 0.33) = +3.005783."""
        base = log_likelihood(self.emulator, self.training, self.fit_of(), [POINT])[0]
        doubled = log_likelihood(self.emulator, self.training, self.fit_of(4.0), [POINT])[0]
        assert_approx(doubled - base, -(1 / 0.15 + 4 / 0.33), rel_tol=1e-12)

    def test_piecewise_constant_in_the_nearest_runs_noise(self):
        """With a constant mean, a point whose nearest runs are POINT's (r0 for c0 and c2) has
        POINT's log L exactly; one nearer r1 takes c0's V from r1 (0.09, not 0.04) and c2's from
        r2 (0.25, not 0.01), and log L jumps."""
        fit_ = self.fit_of()
        same = log_likelihood(self.emulator, self.training, fit_, [[0.25, 0.15, 0.3, 0.6]])[0]
        self.assertEqual(same, log_likelihood(self.emulator, self.training, fit_, [POINT])[0])
        moved = log_likelihood(self.emulator, self.training, fit_, [[0.85, 0.85, 1.0, 0.0]])[0]
        S = (0.05 + 0.01 + 0.09 + 0.05, 0.04 + 0.16 + 0.09 + 0.04, 0.10 + 0.05 + 0.25 + 0.04)
        expected = -0.5 * (
            2 * (1 / S[0] + 4 / S[1]) + 0.5 / S[2] + sum(math.log(value) for value in S)
        )
        assert_approx(moved, expected, rel_tol=1e-12)
        self.assertNotEqual(moved, same)


class TestTermsHandWorked(unittest.TestCase):
    """:func:`posterior._terms`'s second-largest ``I`` on test_region's hand-worked case, built by
    :class:`test_region.TestHandWorked`'s own fixture (its setUp: the :class:`FakeEmulator`, the
    training data, and its ``fit_of``), the noise lookup and usable columns built from them as
    :func:`log_likelihood` builds them. At POINT, as TestHandWorked works it out:

        c0: |1 - 0|   / sqrt(0.05 + 0.01 + 0.04 + 0.01 + 0.04) = 1 / sqrt(0.15) = 2.5819889
        c1: |2.5-0.5| / sqrt(0.04 + 0    + 0.16 + 0.09 + 0.04) = 2 / sqrt(0.33) = 3.4815531
        c2: |3 - 2|   / sqrt(0.10 + 0.05 + 0.01 + 0.04 + 0)    = 1 / sqrt(0.20) = 2.2360680

    (var_emu + nugget + V + sigma_obs^2 + sigma_disc^2), so the second-largest is c0's 1 /
    sqrt(0.15). Without c0's nugget 0.01 it would be 1 / sqrt(0.14) = 2.6726124."""

    def setUp(self):
        case = test_region.TestHandWorked("test_known_good_every_term_and_the_nearest_run")
        case.setUp()
        self.addCleanup(case.doCleanups)
        fit_ = case.fit_of(C0, C1, C2)
        self.emulator = case.emulator
        self.columns = usable_columns(fit_, case.emulator, case.training)
        self.lookup = NoiseLookup(case.training, self.columns.columns)
        self.weights = column_weights(fit_, self.columns)

    def second(self) -> float:
        terms = _terms(self.emulator, self.lookup, self.columns, self.weights, np.array([POINT]))
        return float(terms.second[0])

    def test_known_good_the_second_largest_is_c0s(self):
        self.assertEqual([c.column.label for c in self.columns.columns], ["c0", "c1", "c2"])
        assert_approx(1 / math.sqrt(0.15), 2.5819889, rel_tol=1e-7)
        assert_approx(self.second(), 1 / math.sqrt(0.15), rel_tol=1e-12)

    def test_known_bad_the_nugget_is_not_omitted(self):
        """1 / sqrt(0.14), the value with c0's nugget 0.01 left out of its denominator, is not
        what _terms gives."""
        assert_approx(1 / math.sqrt(0.14), 2.6726124, rel_tol=1e-7)
        self.assertFalse(math.isclose(self.second(), 1 / math.sqrt(0.14), rel_tol=1e-6))


# The prior and the shared prediction.


class DiscPosteriorCase(AnalyticCase):
    """test_region's disc emulator (two columns, I = 1 + 2 r^2 / R^2, non-implausible inside the
    disc of radius 0.3 about (0.5, 0.5)) and its region at SubSteps 20, inert 0.25."""

    def setUp(self):
        super().setUp()
        self.columns = [column("d0"), column("d1")]
        X = [[0.1, 0.2, 0.3, 0.4], [0.6, 0.5, 0.2, 0.7], [0.9, 0.8, 0.9, 0.1]]
        self.training = training(self.inputs, X, np.full((3, 2), FLOOR), self.columns)
        observed = [(c, 0.0, 0.0) for c in self.columns]
        self.fit = weighted_fit(self.spec, [("s", 1.0, 0.0, observed)])

    def disc(self, var_emu=1.0, n=1024):
        emulator = FakeEmulator(self.inputs, self.columns, disc_mean, [var_emu] * 2, [0.0, 0.0])
        return emulator, region(emulator, self.training, self.fit, n, 7, 20, 0.25)


class TestCheckDefinitionRefused(DiscPosteriorCase):
    """R12: the likelihood, the prior and the weights refuse a check definition passed where a fit
    definition is needed (PosteriorError, exit 1 through the command line), naming the type found,
    before anything is predicted; the same calls with the fit definition are the known-good."""

    def test_known_bad_a_check_definition_is_refused_by_name(self):
        emulator, result = self.disc()
        check = CheckDefinition(Path("held.yaml"), "held", (), "c" * 64, {}, self.spec)
        emulator.predicted.clear()
        point = [[0.5, 0.5, U_SUBSTEPS_20, 0.25]]
        calls = (
            ("the likelihood", lambda: log_likelihood(emulator, self.training, check, point)),
            ("the posterior's prior", lambda: prior_region(emulator, self.training, check, result)),
            ("the posterior's weights", lambda: column_weights(check, None)),
        )
        for what, call in calls:
            with self.subTest(what=what):
                with self.assertRaises(PosteriorError) as caught:
                    call()
                message = str(caught.exception)
                self.assertIn(f"{what} needs a fit definition, found a CheckDefinition", message)
                self.assertIn("'held' (held.yaml)", message)
        self.assertEqual(emulator.predicted, [])
        self.assertTrue(np.isfinite(log_likelihood(emulator, self.training, self.fit, point)[0]))
        self.assertFalse(prior_region(emulator, self.training, self.fit, result).empty)


class TestLogPrior(DiscPosteriorCase):
    def test_known_good_inside_and_known_bad_outside(self):
        """The disc's centre is 0; (0.9, 0.9), at r = 0.566, has I = 1 + 2 x 0.32 / 0.09 = 8.1 >
        3, so -inf; (1.2, 0.5) and (0.5, -0.1) are outside the box: -inf, never predicted."""
        emulator, result = self.disc()
        prior = prior_region(emulator, self.training, self.fit, result)
        self.assertFalse(prior.empty)
        emulator.predicted.clear()
        values = log_prior(prior, full([[0.5, 0.5], [0.9, 0.9], [1.2, 0.5], [0.5, -0.1]]))
        self.assertEqual(values.tolist(), [0.0, -np.inf, -np.inf, -np.inf])
        self.assertEqual(sum(len(x) for x in emulator.predicted), 2)

    def test_an_empty_region_is_the_whole_box_flagged(self):
        """var_emu 0.01 empties the region (test_region's deflated variance): the prior is 0 at
        every point of the box, (0.9, 0.9) included, and -inf outside it."""
        emulator, result = self.disc(var_emu=0.01)
        self.assertEqual(result.count, 0)
        prior = prior_region(emulator, self.training, self.fit, result)
        self.assertTrue(prior.empty)
        values = log_prior(prior, full([[0.5, 0.5], [0.9, 0.9], [1.2, 0.5]]))
        self.assertEqual(values.tolist(), [0.0, 0.0, -np.inf])
        self.assertIn("region is empty", EMPTY_PRIOR)

    def test_the_posterior_shares_one_prediction_per_point(self):
        """Five points, one outside the box: four predicted rows, each once, conditioned at the
        region's SubSteps and inert values; each value is log L + log prior, and the second-largest
        I it used is region.implausibility's."""
        emulator, result = self.disc()
        prior = prior_region(emulator, self.training, self.fit, result)
        posterior = LogPosterior(prior)
        unit = np.array([[0.5, 0.5], [0.6, 0.45], [0.9, 0.9], [0.3, 0.7], [1.5, 0.5]])
        emulator.predicted.clear()
        values = posterior(unit)
        predicted = np.vstack(emulator.predicted)
        self.assertEqual(predicted.shape[0], 4)
        self.assertEqual(posterior.evaluations, 4)
        np.testing.assert_array_equal(predicted[:, 2], U_SUBSTEPS_20)
        np.testing.assert_array_equal(predicted[:, 3], 0.25)
        expected = log_likelihood(emulator, self.training, self.fit, full(unit[:4]))
        expected = expected + log_prior(prior, full(unit[:4]))
        np.testing.assert_array_equal(values[:4], expected)
        self.assertEqual(values[4], -np.inf)
        second = implausibility(emulator, self.training, self.fit, full(unit[:4])).second
        np.testing.assert_array_equal(np.isfinite(values[:4]), second < 3.0)


# The effective sample size.


def ar1(rho: float, steps: int, walkers: int, seed: int) -> np.ndarray:
    """Stationary AR(1) chains x_t = rho x_{t-1} + e_t, e_t ~ N(0, 1), shape (steps, walkers)."""
    rng = np.random.default_rng(seed)
    noise = rng.normal(size=(steps, walkers))
    x = np.empty((steps, walkers))
    x[0] = noise[0] / math.sqrt(1.0 - rho**2)
    for t in range(1, steps):
        x[t] = rho * x[t - 1] + noise[t]
    return x


class TestAutocorrelation(unittest.TestCase):
    """AR(1): rho(t) = rho^t, so tau = 1 + 2 sum_{t>=1} rho^t = 1 + 2 rho / (1 - rho) = (1 + rho)
    / (1 - rho): 1 at rho 0, 3 at 0.5 (1 + 2 x 1), 19 at 0.9 (1 + 2 x 9). The window c tau
    truncates at most rho^(5 tau) of the sum (0.9^95 = 4.5e-5, negligible). Sokal's variance of
    the estimate is 2 (2M + 1) / N tau^2 with M ~ 5 tau and N = 20,000 x 16 draws: a relative sd
    of 0.035 at rho 0.9 (M ~ 95), so the tolerance 0.15 is over four sd."""

    def test_known_good_tau_and_ess_against_the_closed_form(self):
        for rho, seed in ((0.0, 1), (0.5, 2), (0.9, 3)):
            chain = ar1(rho, 20_000, 16, seed)
            result = autocorrelation(chain)
            tau = (1 + rho) / (1 - rho)
            assert_approx(result.tau[0], tau, rel_tol=0.15)
            self.assertTrue(result.window_found[0])
            self.assertGreaterEqual(result.window[0], 5 * result.tau[0])
            self.assertEqual(result.draws, 320_000)
            assert_approx(result.ess[0], 320_000 / tau, rel_tol=0.15)
            self.assertEqual(shortfalls(result, 1000), ())

    def test_several_parameters_and_one_walker_axis(self):
        chain = np.stack([ar1(0.0, 5000, 8, 4), ar1(0.9, 5000, 8, 5)], axis=2)
        result = autocorrelation(chain)
        self.assertEqual(result.tau.shape, (2,))
        self.assertLess(result.tau[0], result.tau[1])

    def test_known_bad_a_chain_too_short_is_a_shortfall(self):
        """rho 0.99 (tau 199) over 300 steps of 4 walkers: 1,200 draws give an ESS of at most a
        few tens, far below 1,000, and the window is not reached within the chain or the ESS is
        short; either way the parameter is reported."""
        result = autocorrelation(ar1(0.99, 300, 4, 6))
        [short] = shortfalls(result, 1000)
        self.assertEqual(short.index, 0)
        self.assertLess(short.ess, 1000)
        self.assertIn("1000" if short.window_found else "lower bound", short.reason(1000))

    def test_known_bad_a_walker_that_never_moves(self):
        """A stuck walker counts as fully correlated: rho(t) = 1 for it, so the window is never
        satisfied within a short chain and the parameter is a shortfall."""
        chain = ar1(0.0, 200, 4, 7)
        chain[:, 0] = 1.0
        result = autocorrelation(chain)
        self.assertFalse(result.window_found[0])
        self.assertEqual(len(shortfalls(result, 10)), 1)


# The sampler on a Gaussian likelihood.

MU = np.array([0.45, 0.55])
SD = np.array([0.05, 0.08])
RHO = 0.8
COVARIANCE = np.array([[SD[0] ** 2, RHO * SD[0] * SD[1]], [RHO * SD[0] * SD[1], SD[1] ** 2]])


class GaussianCase(AnalyticCase):
    """An exact emulator whose likelihood is the Gaussian N(MU, COVARIANCE) in (u_Alpha, u_Gamma):
    columns g0, g1 with mean L u, targets L MU, S = 1 + 1e-10 and weight 1, where L^T L is the
    precision, so -1/2 sum_k (E_k - z_k)^2 / S = -1/2 (u - MU)^T P (u - MU) / (1 + 1e-10) (a
    covariance inflated by 1e-10, negligible); ln S is constant. The cut is 1e9, so the region is
    the whole box: no restriction. MU is 6 sd inside the box in each parameter (0.45 - 6 x 0.05 =
    0.15, 0.55 + 5.6 x 0.08 = 1), so the box truncates a negligible mass."""

    def setUp(self):
        super().setUp()
        self.L = np.linalg.cholesky(np.linalg.inv(COVARIANCE)).T
        columns = [column("g0", "g"), column("g1", "g")]
        L = self.L
        self.emulator = FakeEmulator(
            self.inputs, columns, lambda X: X[:, :2] @ L.T, [1.0, 1.0], [0.0, 0.0]
        )
        self.training = training(
            self.inputs, [[0.5, 0.5, 0.5, 0.5]], np.full((1, 2), FLOOR), columns
        )
        z = L @ MU
        observed = [(c, float(value), 0.0) for c, value in zip(columns, z, strict=True)]
        self.fit = weighted_fit(self.spec, [("g", 1.0, 0.0, observed)], cut=1e9)

    def sample(self, settings, n=256, seed=11):
        result = region(self.emulator, self.training, self.fit, n, 0, 20, 0.25)
        prior = prior_region(self.emulator, self.training, self.fit, result)
        starts = choose_starts(prior, result, settings.walkers_for(2), seed)
        chain = stretch_sampler(
            LogPosterior(prior), starts, settings.walkers_for(2), seed, settings
        )
        return result, chain


class TestGaussianSampler(GaussianCase):
    """Known-good: the sampler recovers N(MU, COVARIANCE). With n_eff the smaller measured ESS:

    * the mean within 4 sd / sqrt(n_eff);
    * a quantile x_p within 4 sqrt(p (1 - p) / n_eff) / f(x_p), f the normal density there
      (p = 0.16, 0.84 for 68%; 0.05, 0.95 for 90%);
    * r within 4 (1 - RHO^2) / sqrt(n_eff), the large-sample sd of a Pearson r;
    * each marginal by a Kolmogorov-Smirnov test at the 1% level, on draws thinned to every
      ceil(tau)-th step of each walker (nearly independent draws, as the test assumes).
    """

    def test_known_good_mean_intervals_correlation_and_marginals(self):
        settings = SamplerSettings(ess=1000, min_draws=20_000, max_steps=20_000)
        result, chain = self.sample(settings)
        self.assertTrue(result.non_implausible.all())
        self.assertEqual(chain.stopped, "converged", chain.shortfalls)
        self.assertTrue(chain.converged)
        self.assertGreater(chain.accepted, 0.2)
        n_eff = float(chain.autocorrelation.ess.min())
        self.assertGreaterEqual(n_eff, 1000)
        parameters = self.spec.parameters.searched
        summary = summarise(Draws(chain.chain, parameters, result.ranges), (0.68, 0.90))
        for d, entry in enumerate(summary.parameters):
            assert_approx(entry.mean[0], MU[d], abs_tol=4 * SD[d] / math.sqrt(n_eff))
            for level in (0.68, 0.90):
                tail = (1 - level) / 2
                for p, value in zip((tail, 1 - tail), entry.interval(level).unit, strict=True):
                    x = stats.norm.ppf(p, MU[d], SD[d])
                    density = stats.norm.pdf(x, MU[d], SD[d])
                    tolerance = 4 * math.sqrt(p * (1 - p) / n_eff) / density
                    assert_approx(value, x, abs_tol=tolerance)
        assert_approx(summary.correlation[0, 1], RHO, abs_tol=4 * (1 - RHO**2) / math.sqrt(n_eff))
        self.assertEqual([(i, j) for i, j, _ in summary.strong_pairs], [(0, 1)])
        step = int(math.ceil(float(chain.autocorrelation.tau.max())))
        thinned = chain.chain[::step].reshape(-1, 2)
        for d in range(2):
            test = stats.kstest(thinned[:, d], stats.norm(MU[d], SD[d]).cdf)
            self.assertGreater(test.pvalue, 0.01, (d, test, thinned.shape))

    def test_known_bad_a_step_limit_reports_the_shortfall(self):
        """Ten steps of 8 walkers cannot reach an ESS of 1,000: the sampler stops at the limit,
        every parameter is a shortfall and the retained draws (5 steps x 8) are below the
        minimum."""
        settings = SamplerSettings(ess=1000, min_draws=1000, max_steps=10)
        _, chain = self.sample(settings)
        self.assertEqual((chain.steps, chain.burn, chain.draws), (10, 5, 40))
        self.assertEqual(chain.stopped, "max_steps")
        self.assertFalse(chain.converged)
        self.assertTrue(chain.draws_short)
        self.assertEqual([entry.index for entry in chain.shortfalls], [0, 1])

    def test_the_same_seed_gives_the_same_chain(self):
        settings = SamplerSettings(ess=10, min_draws=100, max_steps=40)
        first = self.sample(settings)[1].chain
        np.testing.assert_array_equal(first, self.sample(settings)[1].chain)
        self.assertFalse(np.array_equal(first, self.sample(settings, seed=12)[1].chain))


# The prior's restriction and a flat likelihood.


class TestPriorRestriction(DiscPosteriorCase):
    """Three columns: d0 and d1 the disc's (weight 1e-9, so they add at most 1e-9 x 2 x 7.7^2 to
    -2 log L: nothing), and g with E = (u_Alpha - 0.8) / 0.1, z = 0, S = 1 (weight 1), a Gaussian
    in u_Alpha centred on the disc's edge at (0.8, 0.5), flat in u_Gamma. The second-largest of
    {I_d, I_d, I_g} is I_d whatever I_g is, so the region is still the disc. The likelihood's
    mass outside the disc, worked out on a 400 x 400 grid of the unit square, is above a half:
    without the prior's restriction most draws would fall outside it."""

    def test_known_good_no_draw_outside_the_region(self):
        columns = [*self.columns, column("g", "t")]

        def mean(X):
            return np.column_stack([disc_mean(X), (X[:, 0] - 0.8) / 0.1])

        emulator = FakeEmulator(self.inputs, columns, mean, [1.0] * 3, [0.0] * 3)
        data = training(self.inputs, [[0.5, 0.5, 0.5, 0.5]], np.full((1, 3), FLOOR), columns)
        disc = [(c, 0.0, 0.0) for c in self.columns]
        fit_ = weighted_fit(
            self.spec, [("s", 1e-9, 0.0, disc), ("t", 1.0, 0.0, [(columns[2], 0.0, 0.0)])]
        )
        grid = (np.arange(400) + 0.5) / 400
        ua, ug = np.meshgrid(grid, grid, indexing="ij")
        weight = np.exp(-0.5 * ((ua - 0.8) / 0.1) ** 2)
        outside = np.hypot(ua - 0.5, ug - 0.5) >= RADIUS
        self.assertGreater(weight[outside].sum() / weight.sum(), 0.5)

        result = region(emulator, data, fit_, 1024, 7, 20, 0.25)
        prior = prior_region(emulator, data, fit_, result)
        starts = choose_starts(prior, result, 8, 3)
        settings = SamplerSettings(ess=200, min_draws=8000, max_steps=4000)
        chain = stretch_sampler(LogPosterior(prior), starts, 8, 3, settings)
        samples = chain.chain.reshape(-1, 2)
        r = np.hypot(samples[:, 0] - 0.5, samples[:, 1] - 0.5)
        self.assertTrue(np.all(r < RADIUS * (1 + 1e-9)), r.max())
        self.assertGreater(r.max(), 0.29)  # the mass reaches the edge
        self.assertGreater(samples[:, 0].mean(), 0.55)  # pulled towards the edge, not the centre
        check = implausibility(emulator, data, fit_, full(samples[:: max(1, len(samples) // 500)]))
        self.assertTrue(np.all(check.second < 3.0))


class TestFlatLikelihood(AnalyticCase):
    """A box region: columns b0, b1 with I = 3 max(|u_Alpha - 0.4| / 0.2, |u_Gamma - 0.6| / 0.3),
    below 3 exactly inside [0.2, 0.6] x [0.3, 0.9]; weight 1e-12, so the chi^2 term moves log L
    by at most 1e-12 x 2 x 7.5^2 / 2 (flat). The posterior is uniform on the box: in u_Alpha the
    central interval at level L is [0.2 + 0.4 (1 - L) / 2, 0.6 - 0.4 (1 - L) / 2], so 68% is
    [0.264, 0.536], 90% [0.22, 0.58], 99.74% [0.20052, 0.59948]; in u_Gamma width 0.6 about 0.6.
    A uniform quantile's Monte Carlo sd is sqrt(p (1 - p) / n_eff) x the width; the tolerance is
    four of them. The containment interval matches the region's own extent (its Slice 2 min-max)
    within 0.01."""

    def test_known_good_intervals_match_the_regions_extent(self):
        columns = [column("b0"), column("b1")]

        def mean(X):
            value = 3 * np.maximum(np.abs(X[:, 0] - 0.4) / 0.2, np.abs(X[:, 1] - 0.6) / 0.3)
            return np.column_stack([value, value])

        emulator = FakeEmulator(self.inputs, columns, mean, [1.0, 1.0], [0.0, 0.0])
        data = training(self.inputs, [[0.5, 0.5, 0.5, 0.5]], np.full((1, 2), FLOOR), columns)
        fit_ = weighted_fit(self.spec, [("s", 1e-12, 0.0, [(c, 0.0, 0.0) for c in columns])])
        result = region(emulator, data, fit_, 2**14, 7, 20, 0.25)
        prior = prior_region(emulator, data, fit_, result)
        starts = choose_starts(prior, result, 8, 5)
        settings = SamplerSettings(ess=1000, min_draws=20_000, max_steps=20_000)
        chain = stretch_sampler(LogPosterior(prior), starts, 8, 5, settings)
        self.assertTrue(chain.converged, chain.shortfalls)
        n_eff = float(chain.autocorrelation.ess.min())
        levels = (0.68, 0.90, 0.9974)
        draws = Draws(chain.chain, self.spec.parameters.searched, result.ranges)
        summary = summarise(draws, levels)
        for entry, (low, high) in zip(summary.parameters, ((0.2, 0.6), (0.3, 0.9)), strict=True):
            width = high - low
            for level in levels[:2]:
                tail = (1 - level) / 2
                tolerance = 4 * math.sqrt(tail * (1 - tail) / n_eff) * width
                interval = entry.interval(level)
                assert_approx(interval.unit[0], low + tail * width, abs_tol=tolerance)
                assert_approx(interval.unit[1], high - tail * width, abs_tol=tolerance)
                assert_approx(interval.width, level * width, abs_tol=2 * tolerance)
            region_low, region_high = entry.non_implausible.unit
            assert_approx(region_low, low, abs_tol=0.01)
            assert_approx(region_high, high, abs_tol=0.01)
            containment = entry.interval(0.9974).unit
            assert_approx(containment[0], region_low, abs_tol=0.01)
            assert_approx(containment[1], region_high, abs_tol=0.01)
        self.assertEqual(summary.parameters[0].non_implausible, result.ranges[0])


class TestAcceptanceFraction(unittest.TestCase):
    """The sampler's acceptance fraction (accepted proposals over steps x walkers) at its two ends,
    one parameter, the minimum two walkers, four steps (eight proposals: each step moves each half
    of one walker once)."""

    STARTS = [[0.25], [0.75]]
    SETTINGS = SamplerSettings(ess=1, min_draws=1, max_steps=4, chunk=4)

    def test_known_good_a_constant_log_prob_accepts_every_proposal(self):
        """A proposal is accepted when ln u < (D - 1) ln z + ln p(Y) - ln p(X_k), u uniform on [0,
        1). With D = 1 and a constant ln p the right side is 0 exactly, and ln u < 0 for every u in
        [0, 1) (ln 0 = -inf): every proposal is accepted, 8 of 8, so the fraction is 1.0."""
        chain = stretch_sampler(lambda X: np.zeros(len(X)), self.STARTS, 2, 0, self.SETTINGS)
        self.assertEqual(chain.steps, 4)
        self.assertEqual(chain.accepted, 1.0)

    def test_known_bad_a_log_prob_of_minus_infinity_accepts_none(self):
        """A log_prob finite (0) on its first call, the walkers' starts (a start without density is
        refused), and -inf on every later call, the proposals: the right side is -inf and ln u <
        -inf never holds, so no proposal is accepted, 0 of 8, and no walker moves."""
        calls = []

        def first_call_only(X):
            calls.append(len(X))
            return np.zeros(len(X)) if len(calls) == 1 else np.full(len(X), -np.inf)

        chain = stretch_sampler(first_call_only, self.STARTS, 2, 0, self.SETTINGS)
        self.assertEqual(chain.accepted, 0.0)
        self.assertEqual(calls, [2] + [1] * 8)
        self.assertTrue(np.all(chain.chain == np.array(self.STARTS)[None, :, :]))


# The summaries.

LINEAR = SimpleNamespace(name="P", scale="linear", range=(0.0, 10.0))
LOG = SimpleNamespace(name="Q", scale="log", range=(1.0, 100.0))


class TestSummarise(unittest.TestCase):
    """Draws built by hand, 100 steps of 4 walkers (400 draws, 200 per half).

    P (linear on [0, 10]): each half holds u = (k + 0.5) / 200, k = 0..199, once. The truth 2.5 is
    u = 0.25, and k + 0.5 < 50 for k = 0..49: q = 50 / 200 = 0.25 on the whole chain and on each
    half; inside the default bounds (0.0013, 0.9987): agree.

    Q (log on [1, 100], u = log10(value) / 2): the first half holds u = (k + 0.5) / 400 (in [0,
    0.5)), the second 0.5 + (k + 0.5) / 400. The truth 10 is u = 0.5: q = 1 on the first half
    (above the bounds), 0 on the second (below), 0.5 on the whole (inside): split.
    """

    def draws(self, ranges=None):
        k = np.arange(200).reshape(50, 4)
        p = np.concatenate([(k + 0.5) / 200, (k + 0.5) / 200])
        q = np.concatenate([(k + 0.5) / 400, 0.5 + (k + 0.5) / 400])
        return Draws(np.stack([p, q], axis=2), (LINEAR, LOG), ranges)

    def test_known_good_q_on_the_whole_chain_and_each_half(self):
        summary = summarise(self.draws(), truth={"P": 2.5, "Q": 10.0})
        self.assertEqual(summary.split_bounds, default_split_bounds((0.68, 0.90, 0.9974)))
        assert_approx(summary.split_bounds[0], 0.0013, rel_tol=1e-9)
        p, q = (entry.truth for entry in summary.parameters)
        self.assertEqual((p.q, p.q_first, p.q_second), (0.25, 0.25, 0.25))
        self.assertEqual((p.place(p.q), p.verdict), (INSIDE, AGREE))
        self.assertEqual((q.q, q.q_first, q.q_second), (0.5, 1.0, 0.0))
        self.assertEqual(
            (q.place(q.q), q.place(q.q_first), q.place(q.q_second)), (INSIDE, ABOVE, BELOW)
        )
        self.assertEqual(q.verdict, SPLIT)
        assert_approx(q.unit, 0.5, rel_tol=1e-12)
        document = summary.parameters[1].as_json()["truth"]
        self.assertEqual(document["split_half"], SPLIT)

    def test_known_bad_bounds_passed_in_change_the_verdict(self):
        """With bounds (0.3, 0.7), P's q of 0.25 is below on both halves (still agree); a truth of
        3.5 for P (u 0.35: q 0.35 on both halves) is inside on both."""
        summary = summarise(self.draws(), truth={"P": 2.5, "Q": 10.0}, split_bounds=(0.3, 0.7))
        p = summary.parameters[0].truth
        self.assertEqual((p.place(p.q_first), p.verdict), (BELOW, AGREE))
        summary = summarise(self.draws(), truth={"P": 3.5, "Q": 10.0}, split_bounds=(0.3, 0.7))
        p = summary.parameters[0].truth
        self.assertEqual((p.q, p.place(p.q), p.verdict), (0.35, INSIDE, AGREE))

    def test_intervals_in_every_coordinate_and_the_regions_range(self):
        """P's 0.5-level central interval is the 0.25 and 0.75 quantiles of its 400 draws (the
        200 values twice: numpy's linear quantile gives 0.25 and 0.75 up to half a spacing), so
        5 x [0.5, 1.5] = [2.5, 7.5] physical, width 0.5; Q's mean u = 0.5 is log10 1 + 0.5 x 2 = 1
        in its scale coordinate, physical 10 (the geometric mean)."""
        ranges = (region_module.ParameterRange("P", "linear", (0.1, 0.9), (1, 9), (1, 9), (0, 10)),)
        summary = summarise(self.draws(ranges), levels=(0.5, 0.9))
        p, q = summary.parameters
        interval = p.interval(0.5)
        assert_approx(interval.unit, [0.25, 0.75], abs_tol=0.0025)
        assert_approx(interval.physical, [2.5, 7.5], abs_tol=0.025)
        assert_approx(interval.width, 0.5, abs_tol=0.005)
        assert_approx(q.mean, [0.5, 1.0, 10.0], rel_tol=1e-9)
        q_interval = q.interval(0.9)
        assert_approx(q_interval.scale_coordinate, [2 * u for u in q_interval.unit], rel_tol=1e-12)
        assert_approx(q_interval.physical, [10 ** (2 * u) for u in q_interval.unit], rel_tol=1e-12)
        self.assertEqual(p.non_implausible, ranges[0])
        self.assertIsNone(q.non_implausible)
        self.assertIsNone(p.truth)
        with self.assertRaisesRegex(PosteriorError, "no interval at level 0.68"):
            p.interval(0.68)

    def test_known_good_the_mode_is_the_densest_point_not_the_mean(self):
        """A mixture of N(0.3, 0.03) (weight 0.7) and N(0.7, 0.03) (0.3): the mode is 0.3 (within
        0.01) and the mean 0.7 x 0.3 + 0.3 x 0.7 = 0.42."""
        rng = np.random.default_rng(8)
        values = np.where(
            rng.random(40_000) < 0.7, rng.normal(0.3, 0.03, 40_000), rng.normal(0.7, 0.03, 40_000)
        )
        draws = Draws(np.clip(values, 0, 1).reshape(10_000, 4, 1), (LINEAR,))
        entry = summarise(draws).parameters[0]
        assert_approx(entry.mode[0], 0.3, abs_tol=0.01)
        assert_approx(entry.mean[0], 0.42, abs_tol=0.01)
        assert_approx(entry.mode[2], 3.0, abs_tol=0.1)

    def test_pairs_and_histograms(self):
        """R = P exactly (r = 1) and S independent of both: only the pair P-R is above 0.5; the
        histograms hold every draw, in the cells of the region's 20 x 20 grid."""
        rng = np.random.default_rng(9)
        p = rng.random((500, 4))
        chain = np.stack([p, p, rng.random((500, 4))], axis=2)
        names = [SimpleNamespace(name=n, scale="linear", range=(0.0, 1.0)) for n in "PRS"]
        summary = summarise(Draws(chain, tuple(names)))
        self.assertEqual([(i, j) for i, j, _ in summary.strong_pairs], [(0, 1)])
        assert_approx(summary.strong_pairs[0][2], 1.0, rel_tol=1e-12)
        self.assertEqual(summary.pairs, ((0, 1), (0, 2), (1, 2)))
        self.assertEqual(summary.histograms.shape, (3, 20, 20))
        np.testing.assert_array_equal(summary.histograms.sum(axis=(1, 2)), 2000)
        # P = R: every draw lies on the diagonal cells.
        self.assertEqual(int(np.trace(summary.histograms[0])), 2000)
        self.assertEqual(summarise(Draws(chain, tuple(names)), r_threshold=1.0).strong_pairs, ())

    def test_known_bad_refused_inputs(self):
        for truth, fragment in (
            ({"P": 2.5}, "missing"),
            ({"P": 2.5, "Q": 10.0, "Z": 1.0}, "unknown"),
            ({"P": 11.0, "Q": 10.0}, "searched range"),
            ({"P": float("nan"), "Q": 10.0}, "searched range"),
            ({"P": "x", "Q": 10.0}, "not a number"),
        ):
            with self.assertRaisesRegex(PosteriorError, fragment):
                summarise(self.draws(), truth=truth)
        for levels in ((0.5, 1.0), (0.5, 0.5), ()):
            with self.assertRaises(PosteriorError):
                summarise(self.draws(), levels)


def fixture_summary(widths, correlation) -> Summary:
    """A summary with each parameter's 90% interval of unit width ``widths[d]`` and the
    correlation matrix ``correlation``."""
    parameters = tuple(
        ParameterSummary(
            name,
            "linear",
            (0.0, 1.0),
            (Interval(0.90, (0.0, width), (0.0, width), (0.0, width)),),
            (0.5, 0.5, 0.5),
            (0.5, 0.5, 0.5),
            None,
        )
        for name, width in zip("ABC", widths, strict=True)
    )
    return Summary((0.90,), parameters, np.asarray(correlation), 0.5, (), (), np.zeros(0), 0)


class TestClassify(unittest.TestCase):
    """A (90% width 0.5, r with B 0.8), B (0.9, r with A 0.8), C (0.7, r 0.1 and -0.2)."""

    CORRELATION = [[1.0, 0.8, 0.1], [0.8, 1.0, -0.2], [0.1, -0.2, 1.0]]

    def test_known_good_both_flags_and_their_values(self):
        """At 0.70 and 0.5: A constrained (0.5 <= 0.7) and degenerate (0.8 > 0.5); B degenerate,
        not constrained (0.9 > 0.7); C constrained at exactly 0.7 ("at most"), not degenerate
        (|r| at most 0.2)."""
        a, b, c = classify(fixture_summary((0.5, 0.9, 0.7), self.CORRELATION), 0.70, 0.5)
        self.assertEqual((a.constrained, a.degenerate, a.partners), (True, True, ("B",)))
        self.assertEqual((b.constrained, b.degenerate, b.width), (False, True, 0.9))
        self.assertEqual((c.constrained, c.degenerate, c.partners), (True, False, ()))
        assert_approx(c.max_abs_r, 0.2, rel_tol=1e-12)
        self.assertEqual((a.width_threshold, a.r_threshold), (0.70, 0.5))
        self.assertEqual(a.as_json()["max_abs_r"], 0.8)

    def test_known_bad_the_flags_follow_the_thresholds(self):
        """At 0.4 and 0.9 nothing is constrained (every width above 0.4) or degenerate (no |r|
        above 0.9)."""
        result = classify(fixture_summary((0.5, 0.9, 0.7), self.CORRELATION), 0.4, 0.9)
        self.assertEqual([(e.constrained, e.degenerate) for e in result], [(False, False)] * 3)

    def test_known_bad_an_r_below_the_threshold_is_not_degenerate(self):
        """r(A, B) 0.4 in place of 0.8, the threshold 0.5 unchanged: |r| 0.4 is not above it, so
        A has no partner and is not degenerate, its max |r| 0.4 (0.4 > 0.1); B likewise (0.4 >
        0.2)."""
        correlation = [[1.0, 0.4, 0.1], [0.4, 1.0, -0.2], [0.1, -0.2, 1.0]]
        a, b, _ = classify(fixture_summary((0.5, 0.9, 0.7), correlation), 0.70, 0.5)
        self.assertEqual((a.degenerate, a.partners, a.max_abs_r), (False, (), 0.4))
        self.assertEqual((b.degenerate, b.partners, b.max_abs_r), (False, (), 0.4))

    def test_known_bad_a_summary_without_a_90_percent_interval(self):
        summary = fixture_summary((0.5, 0.9, 0.7), self.CORRELATION)
        broken = replace(
            summary,
            parameters=tuple(
                replace(entry, intervals=(replace(entry.intervals[0], level=0.68),))
                for entry in summary.parameters
            ),
        )
        with self.assertRaisesRegex(PosteriorError, "no interval at level 0.9"):
            classify(broken, 0.7, 0.5)


# The starts.


class TestStarts(DiscPosteriorCase):
    def test_known_good_distinct_non_implausible_starts(self):
        emulator, result = self.disc()
        prior = prior_region(emulator, self.training, self.fit, result)
        starts = choose_starts(prior, result, 8, 0)
        self.assertEqual(np.unique(starts, axis=0).shape, (8, 2))
        r = np.hypot(starts[:, 0] - 0.5, starts[:, 1] - 0.5)
        self.assertTrue(np.all(r < RADIUS))
        sample = {tuple(point) for point in result.points[result.non_implausible]}
        self.assertTrue(all(tuple(point) in sample for point in starts))

    def test_an_empty_region_starts_anywhere_in_the_box(self):
        emulator, result = self.disc(var_emu=0.01)
        prior = prior_region(emulator, self.training, self.fit, result)
        starts = choose_starts(prior, result, 8, 0)
        self.assertEqual(np.unique(starts, axis=0).shape, (8, 2))

    def test_known_bad_too_few_distinct_starts_refused(self):
        """A sample of 16 holds about pi 0.09 x 16 = 4.5 disc points, fewer than 8 walkers."""
        emulator, result = self.disc(n=16)
        self.assertLess(result.count, 8)
        prior = prior_region(emulator, self.training, self.fit, result)
        with self.assertRaisesRegex(PosteriorError, "give a larger --n"):
            choose_starts(prior, result, 8, 0)

    def test_known_bad_sampler_refusals(self):
        def flat(unit):
            return np.zeros(len(unit))

        starts = np.random.default_rng(0).random((8, 2))
        with self.assertRaisesRegex(PosteriorError, "not distinct"):
            stretch_sampler(flat, np.vstack([starts[:7], starts[:1]]), 8, 0)
        with self.assertRaisesRegex(PosteriorError, "at least twice"):
            stretch_sampler(flat, starts[:3], 3, 0)
        with self.assertRaisesRegex(PosteriorError, "for 6 walkers"):
            stretch_sampler(flat, starts, 6, 0)
        with self.assertRaisesRegex(PosteriorError, "no posterior density"):
            stretch_sampler(lambda unit: np.full(len(unit), -np.inf), starts, 8, 0)
        for settings, fragment in (
            (SamplerSettings(burn_fraction=1.0), "burn-in"),
            (SamplerSettings(ess=0), "--ess"),
            (SamplerSettings(max_steps=0), "--max-steps"),
        ):
            with self.assertRaisesRegex(PosteriorError, fragment):
                stretch_sampler(flat, starts, 8, 0, settings)
        with self.assertRaisesRegex(PosteriorError, "--posterior-seed"):
            stretch_sampler(flat, starts, 8, 2**32)


# The command.


class TestPosteriorCommand(RegionCommandCase):
    """``region --posterior`` on test_validation's fixture store (two searched parameters, so 8
    walkers by default) with the wide fit definition (the whole box non-implausible)."""

    QUICK = ("--ess", "20", "--min-draws", "400", "--max-steps", "300")

    def posterior_files(self):
        return sorted((self.store / REGIONS).glob(f"*/{POSTERIOR_JSON}"))

    def test_known_good_writes_identities_settings_seeds_and_truth(self):
        truth = self.write({"Alpha": 0.05, "Gamma": 0.3}, "truth.yaml")
        status, out, err = self.region(
            "--posterior",
            *self.QUICK,
            "--posterior-seed",
            "5",
            "--truth",
            str(truth),
            fit=self.wide_path,
        )
        self.assertEqual(status, 0, err)
        [path] = self.posterior_files()
        region_path = path.parent / REGION_JSON
        document = json.loads(path.read_text())
        region_document = json.loads(region_path.read_text())
        self.assertEqual(
            document["region"],
            {"file": str(region_path), "sha256": sha256_bytes(region_path.read_bytes())},
        )
        for key in ("spec", "reducer_set_identity", "fit_definition", "emulator", "training"):
            self.assertEqual(document[key], region_document[key], key)
        self.assertEqual(document["region_settings"]["seed"], 0)
        settings = document["settings"]
        self.assertEqual(
            (settings["walkers"], settings["ess_target"], settings["min_draws"]), (8, 20, 400)
        )
        self.assertEqual((settings["max_steps"], settings["posterior_seed"]), (300, 5))
        self.assertEqual((settings["burn_fraction"], settings["stretch_scale"]), (0.5, 2.0))
        self.assertEqual(document["levels"], [0.68, 0.9, 0.9974])
        self.assertFalse(document["region_empty"])
        self.assertIn("unweighted", document["likelihood"])
        self.assertIn("piecewise constant", document["likelihood_noise"])
        self.assertIn("flat in log10", document["prior"])
        npz = path.parent / POSTERIOR_NPZ
        self.assertEqual(document["npz"]["sha256"], sha256_bytes(npz.read_bytes()))
        convergence = document["convergence"]
        chain = np.load(npz)["chain"]
        self.assertEqual(chain.shape, (convergence["retained_steps"], 8, 2))
        self.assertEqual(convergence["retained_draws"], chain.shape[0] * 8)
        self.assertEqual([p["name"] for p in convergence["parameters"]], ["Alpha", "Gamma"])
        self.assertEqual(document["truth"]["sha256"], sha256_bytes(truth.read_bytes()))
        for entry in document["summary"]["parameters"]:
            check = entry["truth"]
            for key in ("q", "q_first_half", "q_second_half"):
                self.assertTrue(0.0 <= check[key] <= 1.0, check)
            self.assertIn(check["split_half"], (AGREE, SPLIT))
            self.assertEqual(len(entry["intervals"]), 3)
        self.assertIn("posterior: 8 walkers", out)
        self.assertIn("truth Alpha 0.05: q", out)
        self.assertIn("first half", out)
        self.assertIn("levels: 0.68, 0.9, 0.9974", out)
        self.assertIn(f"wrote {path}", out)
        self.assertEqual(len(document["starts"]["unit"]), 8)

    def test_known_bad_a_step_limit_is_a_shortfall_still_exiting_0(self):
        status, out, err = self.region(
            "--posterior", "--max-steps", "4", "--posterior-seed", "1", fit=self.wide_path
        )
        self.assertEqual(status, 0, err)
        self.assertIn("shortfall: Alpha", out)
        self.assertIn("shortfall: Gamma", out)
        self.assertIn("below the minimum 200000", out)
        [path] = self.posterior_files()
        convergence = json.loads(path.read_text())["convergence"]
        self.assertEqual((convergence["stopped"], convergence["converged"]), ("max_steps", False))
        self.assertEqual([e["name"] for e in convergence["shortfall"]], ["Alpha", "Gamma"])

    def test_known_bad_refusals_before_the_sample_is_computed(self):
        """Each exits 1 without computing the region (region() never called) or writing a file."""
        missing = self.write({"Alpha": 0.05}, "missing.yaml")
        cases = (
            (("--ess", "5"), "only go with --posterior"),
            (("--truth", str(missing)), "only go with --posterior"),
            (("--posterior", "--walkers", "3"), "at least twice"),
            (("--posterior", "--posterior-seed", str(2**32)), "--posterior-seed"),
            (("--posterior", "--truth", str(missing)), "missing ['Gamma']"),
            (("--posterior", "--truth", str(self.root / "absent.yaml")), "not a readable truth"),
        )
        with mock.patch.object(region_module, "region", side_effect=AssertionError("computed")):
            for arguments, fragment in cases:
                status, out, err = self.region(*arguments, fit=self.wide_path)
                self.assertEqual(status, 1, (arguments, err))
                self.assertIn(fragment, err)
                self.assertNotIn("region of fit definition", out)
        self.assertEqual(self.region_files(), [])

    def test_known_bad_too_few_distinct_starts_writes_nothing(self):
        """A sample of 2 points has fewer than 8 distinct starts: exit 1 naming a larger --n,
        after the sample is computed but before anything is written."""
        status, _, err = self.region("--n", "2", "--posterior", fit=self.wide_path)
        self.assertEqual(status, 1, err)
        self.assertIn("give a larger --n", err)
        self.assertEqual(self.region_files(), [])

    def test_usage_mistakes_exit_2_and_usage_text(self):
        for arguments in (("--posterior", "--walkers", "0"), ("--posterior", "--ess", "-1")):
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as caught:
                    cli.main(["region", "--spec", "s", "--fit", "f", "--emulator", "e", *arguments])
            self.assertEqual(caught.exception.code, 2)
        launcher = (Path(cli.__file__).resolve().parents[1] / "mimic-bench.py").read_text()
        for fragment in ("--posterior", "--posterior-seed=<n>", "--truth=<file>", "--min-draws"):
            self.assertIn(fragment, launcher)


if __name__ == "__main__":
    unittest.main()
