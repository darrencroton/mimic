"""The posterior: likelihood, prior, sampler, effective sample size, summaries, command.

The functions are shown on test_region's synthetic emulators (:class:`fixtures.FakeEmulator`,
exact means and variances) over test_target_kinds' analytic fixture spec (searched Alpha, log on
[0.02, 0.2], and Gamma, linear on [0, 0.6]; SubSteps a range [10, 50]; the inert coordinate):

* the likelihood at test_region's hand-worked point, every term worked out, the weight on the
  chi^2 term only, and its jump where the nearest training run changes;
* the prior inside and outside the region and the box, over the whole box for an empty region, and
  one prediction per point shared with the likelihood;
* the ESS estimator on AR(1) chains against tau = (1 + rho) / (1 - rho), and a short chain
  reported as a shortfall; its mean over eight seeds within 10% of the truth at 18 and 100 tau,
  where centring each walker on its own mean (the control that must fail) is biased low;
* the split R-hat: about 1 for independent walkers, above 1.1 for walkers in two groups and for a
  mean drifting within every walker, unavailable (``null`` in ``posterior.json``) for a chain of
  three steps and for walkers that never move;
* the sampler on a correlated two-dimensional Gaussian likelihood (an exact emulator, no region
  restriction; the inert coordinate sampled beside it): the mean, the 68% and 90% intervals and
  the correlation within Monte Carlo tolerances, and each marginal by a Kolmogorov-Smirnov test;
* the prior's restriction on a likelihood whose mass straddles a disc region's edge, and a flat
  likelihood on a box region, whose intervals are the box's;
* :func:`summarise`'s truth ``q`` and split-half verdict, its mode, pairs and histograms, and
  :func:`classify` both ways for each flag;
* the inert coordinate sampled flat on its unit range: uniform and unconstrained where nothing
  depends on it, constrained where a column responds to it; the starts' inert draws, their
  fallback to the region's value and the refusal when fewer than half keep a draw; its optional
  truth; and its classification, which never makes a searched parameter degenerate;
* the stop rule: the convergence gate on its own (a split R-hat above 1.1 or unavailable, or a
  chain shorter than 50 tau, is a shortfall named as such), a two-mode target whose walkers never
  cross between the modes reported not converged by its split R-hat, a curved ridge whose chain
  length binds (it converges at 50 tau and would stop near 29 tau on the ESS alone, where it is now
  short), and the checks' geometric spacing on views of the chain;
* the move's mixing on a flat 14-D box, at least five times faster than the stretch move's;
* the stored draws thinned to at most 30,000 steps, the chain and its log posterior alike;
* the starts (too few distinct ones refused) and ``region --posterior`` on test_validation's
  fixture store: its files, identities, settings, seeds, shortfall and truth, its format-2 layout,
  its convergence diagnostics (the estimator, each coordinate's split R-hat and chain length in
  tau, also printed), a posterior without them still read alike by the benchmark and the report,
  and its refusals.
"""

import codecs
import contextlib
import io
import json
import math
import os
import re
import shutil
import sys
import tempfile
import unittest
import warnings
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np
from scipy import stats
from scipy.signal import lfilter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.benchmark as benchmark_module  # noqa: E402
import mimic_bench.cli as cli  # noqa: E402
import mimic_bench.posterior as posterior_module  # noqa: E402
import mimic_bench.region as region_module  # noqa: E402
import mimic_bench.report as report_module  # noqa: E402
from common import assert_approx  # noqa: E402
from fixtures import (  # noqa: E402
    C0,
    C1,
    C2,
    HAND_V,
    HAND_X,
    POINT,
    RADIUS,
    U_SUBSTEPS_20,
    UNREADABLE,
    AnalyticCase,
    BenchmarkCase,
    FakeEmulator,
    HandWorkedCase,
    Refused,
    RegionCommandCase,
    column,
    disc_mean,
    training,
    wide_fit,
    write_row,
)
from mimic_bench.calibration_spec import load_calibration_spec  # noqa: E402
from mimic_bench.component_contracts import ObservedColumn  # noqa: E402
from mimic_bench.fit_definition import (  # noqa: E402
    CheckDefinition,
    FitDefinition,
    FitStatistic,
    load_fit_definition,
)
from mimic_bench.posterior import (  # noqa: E402
    ABOVE,
    AGREE,
    BELOW,
    CENSORED_NOTE,
    CHUNK_STEPS,
    DEFAULT_BURN,
    DEFAULT_MAX_STEPS,
    EMPTY_PRIOR,
    ESS_SHORT,
    FORMAT_VERSION,
    INSIDE,
    LENGTH_SHORT,
    LIKELIHOOD_NOTE,
    MAX_STORED_STEPS,
    MIN_CHAIN_TAUS,
    POSTERIOR_JSON,
    POSTERIOR_NPZ,
    RHAT_MAX,
    RHAT_SHORT,
    RHAT_UNAVAILABLE,
    SPLIT,
    WINDOW_C,
    Autocorrelation,
    Chain,
    Draws,
    Interval,
    LogPosterior,
    ParameterSummary,
    PosteriorError,
    SamplerSettings,
    Summary,
    _terms,
    _walker_acf,
    autocorrelation,
    choose_starts,
    classify,
    column_weights,
    convergence_json,
    default_split_bounds,
    ensemble_sampler,
    log_likelihood,
    log_prior,
    posterior_document,
    posterior_npz_bytes,
    prior_region,
    refuse_format,
    report_posterior,
    sampled_parameters,
    shortfalls,
    split_rhat,
    summarise,
    write_posterior,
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
from mimic_bench.store_files import StoreLock  # noqa: E402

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


def full_sampled(unit) -> np.ndarray:
    """Sampled unit points (u_Alpha, u_Gamma, u_Inert) with u_SubSteps at SubSteps 20's value
    inserted before the inert coordinate, in the emulator's input order."""
    unit = np.atleast_2d(np.asarray(unit, dtype=np.float64))
    n = unit.shape[0]
    return np.column_stack([unit[:, :2], np.full(n, U_SUBSTEPS_20), unit[:, 2]])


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


class TestOneSidedLikelihood(AnalyticCase):
    """An ``upper`` limit on c0 (statistic s, weight 2, target 0.2, sigma_obs 0.1, sigma_disc 0.2),
    whose emulator mean is the point's u_Alpha, beside c2 (statistic t, weight 0.5, mean 3, target
    2, two-sided). Near POINT both columns take r0's V, so S is (0.15, 0.20) as in
    :class:`TestLogLikelihood`, and the limit's term is censored::

        log L = -1/2 [0.5 x 5 + ln 0.20] + 2 ln Phi((0.2 - u_Alpha) / sqrt(0.15))

    with no ln S of the limit's own: 2 ln 0.5 at the limit, near 0 well under it, about
    -(u_Alpha - 0.2)^2 / 0.15 far beyond it."""

    AT_LIMIT = -0.5 * (0.5 * 5 + math.log(0.15) + math.log(0.20))
    TWO_SIDED_TERM = -0.5 * (0.5 * 5 + math.log(0.20))

    def setUp(self):
        super().setUp()
        self.emulator = FakeEmulator(
            self.inputs,
            [C0, C2],
            lambda X: np.column_stack([X[:, 0], np.full(X.shape[0], 3.0)]),
            [0.05, 0.10],
            [0.01, 0.05],
        )
        self.training = training(self.inputs, HAND_X, np.asarray(HAND_V)[:, [0, 2]], [C0, C2])

    def fit_of(self, sense):
        fit_ = weighted_fit(
            self.spec, [("s", 2.0, 0.2, [(C0, 0.2, 0.1)]), ("t", 0.5, 0.0, [(C2, 2.0, 0.2)])]
        )
        s, t = fit_.statistics
        return replace(fit_, statistics=(replace(s, sense=sense), t))

    def log_l(self, sense, alpha):
        point = [[alpha, 0.2, 1.0, 0.0]]
        return log_likelihood(self.emulator, self.training, self.fit_of(sense), point)[0]

    def test_the_ranking_i_is_the_regions_under_a_sense(self):
        """_terms' second-largest I equals region.implausibility's for the ``upper`` fit, on both
        sides of the limit."""
        fit_ = self.fit_of("upper")
        X = np.array([[alpha, 0.2, 1.0, 0.0] for alpha in (0.0, 0.1, 0.19, 0.2, 0.21, 0.6, 1.0)])
        columns = usable_columns(fit_, self.emulator, self.training)
        lookup = NoiseLookup(self.training, columns.columns)
        terms = _terms(self.emulator, lookup, columns, column_weights(fit_, columns), X)
        expected = implausibility(self.emulator, self.training, fit_, X).second
        np.testing.assert_array_equal(terms.second, expected)

    def test_known_good_the_censored_term_without_the_limits_ln_s(self):
        for alpha in (0.0, 0.19, 0.2, 0.21, 0.3):
            phi = 0.5 * (1.0 + math.erf((0.2 - alpha) / math.sqrt(0.15) / math.sqrt(2.0)))
            expected = self.TWO_SIDED_TERM + 2.0 * math.log(phi)
            assert_approx(self.log_l("upper", alpha), expected, rel_tol=1e-12)
        assert_approx(self.log_l("two_sided", 0.2), self.AT_LIMIT, rel_tol=1e-12)


class TestTermsHandWorked(unittest.TestCase):
    """:func:`posterior._terms`'s second-largest ``I`` on test_region's hand-worked case, built by
    :class:`HandWorkedCase`'s own fixture (its setUp: the :class:`FakeEmulator`, the
    training data, and its ``fit_of``), the noise lookup and usable columns built from them as
    :func:`log_likelihood` builds them. At POINT, as TestHandWorked works it out:

        c0: |1 - 0|   / sqrt(0.05 + 0.01 + 0.04 + 0.01 + 0.04) = 1 / sqrt(0.15) = 2.5819889
        c1: |2.5-0.5| / sqrt(0.04 + 0    + 0.16 + 0.09 + 0.04) = 2 / sqrt(0.33) = 3.4815531
        c2: |3 - 2|   / sqrt(0.10 + 0.05 + 0.01 + 0.04 + 0)    = 1 / sqrt(0.20) = 2.2360680

    (var_emu + nugget + V + sigma_obs^2 + sigma_disc^2), so the second-largest is c0's 1 /
    sqrt(0.15). Without c0's nugget 0.01 it would be 1 / sqrt(0.14) = 2.6726124."""

    def setUp(self):
        case = HandWorkedCase()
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
                self.assertIn(what, message)
                self.assertIn("CheckDefinition", message)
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
        """Six sampled points (u_Alpha, u_Gamma, u_Inert), one outside the searched box and one
        outside the inert coordinate's [0, 1]: four predicted rows, each once, at the region's
        SubSteps and each point's own inert value; each value is log L + log prior, and the
        second-largest I it used is region.implausibility's."""
        emulator, result = self.disc()
        prior = prior_region(emulator, self.training, self.fit, result)
        self.assertEqual((prior.searched, prior.sampled), ((0, 1), (0, 1, 3)))
        self.assertEqual(prior.conditioned, {"u_SubSteps": U_SUBSTEPS_20})
        posterior = LogPosterior(prior)
        self.assertEqual(posterior.sampled, (0, 1, 3))
        unit = np.array(
            [
                [0.5, 0.5, 0.1],
                [0.6, 0.45, 0.9],
                [0.9, 0.9, 0.5],
                [0.3, 0.7, 0.0],
                [1.5, 0.5, 0.5],
                [0.5, 0.5, 1.2],
            ]
        )
        emulator.predicted.clear()
        values = posterior(unit)
        predicted = np.vstack(emulator.predicted)
        self.assertEqual(predicted.shape[0], 4)
        self.assertEqual(posterior.evaluations, 4)
        np.testing.assert_array_equal(predicted[:, 2], U_SUBSTEPS_20)
        np.testing.assert_array_equal(predicted[:, 3], unit[:4, 2])
        expected = log_likelihood(emulator, self.training, self.fit, full_sampled(unit[:4]))
        expected = expected + log_prior(prior, full_sampled(unit[:4]))
        np.testing.assert_array_equal(values[:4], expected)
        self.assertEqual(values[4:].tolist(), [-np.inf, -np.inf])
        second = implausibility(emulator, self.training, self.fit, full_sampled(unit[:4])).second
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

    def test_known_bad_a_still_walker_far_from_the_bulk_is_a_shortfall(self):
        """56 AR(1) walkers (rho 0.9, tau 19, sd 2.29), one of them held still 6 and 9 sd from
        the bulk: it enters neither the mean nor the pooled variance, so rho(0) stays 1 and tau
        is the same at both offsets (were it pooled, it would inflate the variance, rho(0) would
        fall below 1 and tau towards 0 or below); the coordinate is a shortfall, its window
        reported as not found, although the chain is long enough to find one."""
        chain = ar1(0.9, 2000, 56, 8)
        sd = 1.0 / math.sqrt(1.0 - 0.9**2)
        self.assertEqual(shortfalls(autocorrelation(chain), 1000), ())
        taus = []
        for distance in (6.0, 9.0):
            still = chain.copy()
            still[:, 0] = distance * sd
            assert_approx(float(_walker_acf(still)[0]), 1.0, rel_tol=1e-12)
            result = autocorrelation(still)
            self.assertGreater(result.tau[0], 0.0)
            self.assertFalse(result.window_found[0])
            [short] = shortfalls(result, 1000)
            self.assertEqual(short.index, 0)
            taus.append(float(result.tau[0]))
        self.assertEqual(taus[0], taus[1])

    def test_known_bad_a_still_walker_beside_a_dominant_alternating_one(self):
        """Four walkers: one still, one alternating +-10 (white noise added), two small white
        noise. Pooled, the alternating walker's lag-1 term is about -3, which overwhelms the still
        walker's 1 / 4: the rule finds a window at lag 1 with tau about 0.02 and an ESS far above
        1,000, which would clear a shortfall the per-walker-centred estimator reported on this chain
        (tau >= 160, no window). A coordinate with a still walker is a shortfall whatever the
        window."""
        rng = np.random.default_rng(1)
        chain = np.zeros((320, 4))
        chain[:, 1] = 10.0 * (-1.0) ** np.arange(320) + rng.normal(size=320)
        chain[:, 2:] = 0.1 * rng.normal(size=(320, 2))
        result = autocorrelation(chain)
        self.assertLess(result.tau[0], 1.0)
        self.assertGreater(result.ess[0], 1000)
        self.assertFalse(result.window_found[0])
        self.assertEqual([entry.index for entry in shortfalls(result, 1000)], [0])

    def test_known_bad_adding_a_still_walker_can_move_the_window_and_lower_tau(self):
        """56 walkers of an oscillating AR(2) process (poles at radius 0.944 and angle 0.505,
        397 steps after 200 discarded): tau about 1.08 at the window lag 6, no shortfall. With
        a 57th walker that never moves, the averaged function is raised at every lag, yet the
        window moves to lag 7, where the moving walkers' sum has fallen, and tau drops to about
        0.09: the still walker's floor cannot be relied on, so the coordinate is a shortfall."""
        r, angle = 0.944, 0.505
        noise = np.random.default_rng(0).normal(size=(597, 56))
        chain = lfilter([1.0], [1.0, -2.0 * r * math.cos(angle), r * r], noise, axis=0)[200:]
        moving = autocorrelation(chain)
        self.assertEqual(shortfalls(moving, 1000), ())
        result = autocorrelation(np.column_stack([chain, np.zeros(397)]))
        self.assertGreater(result.window[0], moving.window[0])
        self.assertLess(result.tau[0], moving.tau[0])
        self.assertFalse(result.window_found[0])
        self.assertEqual([entry.index for entry in shortfalls(result, 1000)], [0])


def per_walker_tau(x: np.ndarray, c: float = WINDOW_C) -> float:
    """The retired estimator, kept only as the control that must fail: each walker of ``x``
    (steps, walkers) centred on its own mean and normalised by its own lag-0 term, averaged over
    the walkers, with the same Sokal window."""
    steps = x.shape[0]
    centred = x - x.mean(axis=0, keepdims=True)
    size = 1 << (2 * steps - 1).bit_length()
    spectrum = np.fft.rfft(centred, n=size, axis=0)
    acf = np.fft.irfft(spectrum * np.conj(spectrum), n=size, axis=0)[:steps]
    taus = 2.0 * np.cumsum((acf / acf[0]).mean(axis=1)) - 1.0
    satisfied = np.flatnonzero(np.arange(steps) >= c * taus)
    return float(taus[satisfied[0] if satisfied.size else steps - 1])


class TestAutocorrelationBias(unittest.TestCase):
    """Stationary AR(1) walkers, rho 0.95, so tau = 1.95 / 0.05 = 39, 56 walkers, seeds 0 to 7.
    A single seed's estimate scatters by about 12% at 18 tau (about 6% at 100 tau), so each
    criterion is on the mean of the eight ratios tau-hat / tau, whose sd is about 4% (2%).
    Measured on these seeds: 0.92 at 18 tau and 1.01 at 100 tau (over 300 other seeds, 0.97 and,
    over 100, 1.00); the per-walker-centred estimator gives 0.64 at 18 tau."""

    RHO = 0.95
    TAU = (1 + RHO) / (1 - RHO)
    SEEDS = range(8)

    def ratios(self, taus: float, estimate) -> list:
        steps = round(taus * self.TAU)
        return [estimate(ar1(self.RHO, steps, 56, seed)) / self.TAU for seed in self.SEEDS]

    def test_known_good_the_mean_ratio_is_within_10_percent_at_18_and_100_tau(self):
        for taus in (18, 100):
            ratios = self.ratios(taus, lambda x: float(autocorrelation(x).tau[0]))
            self.assertLessEqual(abs(float(np.mean(ratios)) - 1.0), 0.10, (taus, ratios))

    def test_known_bad_centring_each_walker_on_its_own_mean_is_biased_low(self):
        ratios = self.ratios(18, per_walker_tau)
        self.assertLessEqual(float(np.mean(ratios)), 0.8, ratios)


class TestSplitRhat(unittest.TestCase):
    """The split R-hat on 1,000 steps of 56 walkers, so m = 112 sequences of n = 500: for
    independent N(0, 1) draws R^2 - 1 = (B / (n W) - 1) / n, whose sd is about sqrt(2 / (m - 1))
    / n = 2.7e-4, so R lies within about 1e-3 of 1 and 0.01 is a wide tolerance; walkers in two
    groups 5 sd apart (B / n about 6.3, so R about 2.7) and a mean drifting by 3 sd within every
    walker (W about 1.19, B / n about 0.57, so R about 1.2) each exceed 1.1."""

    def setUp(self):
        self.chain = np.random.default_rng(20).normal(size=(1000, 56, 3))

    def test_known_good_independent_walkers_give_1(self):
        rhat = split_rhat(self.chain)
        self.assertEqual(rhat.shape, (3,))
        for value in rhat:
            assert_approx(float(value), 1.0, abs_tol=0.01)

    def test_known_bad_two_groups_of_walkers(self):
        chain = self.chain.copy()
        chain[:, :28, 1] += 5.0
        rhat = split_rhat(chain)
        self.assertGreater(rhat[1], 1.1)
        for d in (0, 2):
            assert_approx(float(rhat[d]), 1.0, abs_tol=0.01)

    def test_known_bad_a_mean_drifting_within_every_walker(self):
        """Every walker drifts alike, so the walkers agree with one another: only the split into
        halves sees it."""
        chain = self.chain.copy()
        chain[:, :, 2] += np.linspace(0.0, 3.0, 1000)[:, None]
        self.assertGreater(split_rhat(chain)[2], 1.1)

    def test_unchanged_by_adding_a_large_constant_to_a_narrow_chain(self):
        """Two-valued draws 32 float64 spacings apart (k 2^-53, k 0 or 32), and the same draws
        plus 0.5, exactly (0.5 + k 2^-53 is a float64): R-hat is the same, since each sequence's
        variance is taken less its first draw and the means after centring, so both keep the
        spread's precision."""
        rng = np.random.default_rng(21)
        narrow = rng.integers(0, 2, size=(1000, 56, 1)) * 32 * 2.0**-53
        shifted = narrow + 0.5
        np.testing.assert_array_equal(shifted - 0.5, narrow)  # exact
        expected = float(split_rhat(narrow)[0])
        assert_approx(expected, 1.0, abs_tol=0.01)
        assert_approx(float(split_rhat(shifted)[0]), expected, rel_tol=1e-9)

    def test_a_tiny_move_beside_a_wide_walker_is_not_erased(self):
        """Two walkers over four steps: one moves between 0 and 1e-18, the other between 0.5 and
        0.75. Centring the draws on their mean (0.3125) would round both of the first walker's
        values to -0.3125 and judge its sequences still (NaN); judged on the draws as given, it
        moves. W = (2 x 5e-37 + 2 x 0.03125) / 4 = 0.015625, the means (5e-19, 0.625) give
        B = 2 x 0.3125^2 x 4 / 3 = 0.2604, so R = sqrt((W / 2 + B / 2) / W) = 2.972."""
        chain = np.array([[0.0, 0.5], [1e-18, 0.75], [0.0, 0.5], [1e-18, 0.75]])
        assert_approx(float(split_rhat(chain)[0]), 2.972092, rel_tol=1e-6)

    def test_unavailable_for_three_steps_and_for_walkers_that_never_move(self):
        """NaN for a chain of three steps (a sequence of one step has no variance), for walkers
        that never move (here at distinct points), and for one walker that never moves among
        moving ones (its sequences' variance is zero); recorded as null in posterior.json's
        convergence block, which the JSON writer (no NaN allowed) then accepts."""
        self.assertTrue(np.all(np.isnan(split_rhat(self.chain[:3]))))
        self.assertFalse(np.any(np.isnan(split_rhat(self.chain[:4]))))
        still = self.chain[:200].copy()
        still[:, :, 0] = np.arange(56)
        still[:, 7, 1] = 0.25
        rhat = split_rhat(still)
        self.assertTrue(np.isnan(rhat[0]) and np.isnan(rhat[1]))
        assert_approx(float(rhat[2]), 1.0, abs_tol=0.05)
        for chain in (self.chain[:3], still):
            correlation = autocorrelation(chain)
            record = Chain(
                chain=chain,
                log_prob=np.zeros(chain.shape[:2]),
                steps=2 * chain.shape[0],
                burn=chain.shape[0],
                accepted=0.5,
                autocorrelation=correlation,
                shortfalls=shortfalls(correlation, 1000),
                settings=SamplerSettings(),
                stopped="max_steps",
            )
            parameters = convergence_json(record, ("Alpha", "Gamma", "Inert"), 2)["parameters"]
            expected = [None] * 3 if chain.shape[0] == 3 else [None, None, float(rhat[2])]
            self.assertEqual([p["rhat"] for p in parameters], expected)
            json.dumps(convergence_json(record, ("Alpha", "Gamma", "Inert"), 2), allow_nan=False)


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
        """The posterior's chain over the three sampled coordinates (u_Alpha, u_Gamma and the
        inert coordinate, on which the likelihood does not depend) with the default walkers for
        three, 12."""
        result = region(self.emulator, self.training, self.fit, n, 0, 20, 0.25)
        prior = prior_region(self.emulator, self.training, self.fit, result)
        starts = choose_starts(prior, result, settings.walkers_for(3), seed)
        chain = ensemble_sampler(
            LogPosterior(prior), starts.unit, settings.walkers_for(3), seed, settings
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
        tau = float(chain.autocorrelation.tau.max())
        self.assertGreaterEqual(chain.chain.shape[0], MIN_CHAIN_TAUS * tau)
        self.assertLessEqual(float(split_rhat(chain.chain).max()), RHAT_MAX)
        self.assertGreater(chain.accepted, 0.2)
        n_eff = float(chain.autocorrelation.ess.min())
        self.assertGreaterEqual(n_eff, 1000)
        parameters = sampled_parameters(self.spec)
        draws = Draws(chain.chain, parameters, result.ranges, inert=True)
        summary = summarise(draws, (0.68, 0.90))
        for d, entry in enumerate(summary.parameters[:2]):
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
        thinned = chain.chain[::step].reshape(-1, 3)
        for d in range(2):
            test = stats.kstest(thinned[:, d], stats.norm(MU[d], SD[d]).cdf)
            self.assertGreater(test.pvalue, 0.01, (d, test, thinned.shape))

    def test_known_bad_a_step_limit_reports_the_shortfall(self):
        """Ten steps of 12 walkers cannot reach an ESS of 1,000: the sampler stops at the limit,
        every sampled coordinate (the inert one included) is a shortfall and the retained draws
        (5 steps x 12) are below the minimum."""
        settings = SamplerSettings(ess=1000, min_draws=1000, max_steps=10)
        _, chain = self.sample(settings)
        self.assertEqual((chain.steps, chain.burn, chain.draws), (10, 5, 60))
        self.assertEqual(chain.stopped, "max_steps")
        self.assertFalse(chain.converged)
        self.assertTrue(chain.draws_short)
        self.assertEqual([entry.index for entry in chain.shortfalls], [0, 1, 2])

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
        chain = ensemble_sampler(LogPosterior(prior), starts.unit, 8, 3, settings)
        samples = chain.chain.reshape(-1, 3)
        r = np.hypot(samples[:, 0] - 0.5, samples[:, 1] - 0.5)
        self.assertTrue(np.all(r < RADIUS * (1 + 1e-9)), r.max())
        self.assertGreater(r.max(), 0.29)  # the mass reaches the edge
        self.assertGreater(samples[:, 0].mean(), 0.55)  # pulled towards the edge, not the centre
        thinned = samples[:: max(1, len(samples) // 500)]
        check = implausibility(emulator, data, fit_, full_sampled(thinned))
        self.assertTrue(np.all(check.second < 3.0))


class TestFlatLikelihood(AnalyticCase):
    """A box region: columns b0, b1 with I = 3 max(|u_Alpha - 0.4| / 0.2, |u_Gamma - 0.6| / 0.3),
    below 3 exactly inside [0.2, 0.6] x [0.3, 0.9]; weight 1e-12, so the chi^2 term moves log L
    by at most 1e-12 x 2 x 7.5^2 / 2 (flat). The posterior is uniform on the box: in u_Alpha the
    central interval at level L is [0.2 + 0.4 (1 - L) / 2, 0.6 - 0.4 (1 - L) / 2], so 68% is
    [0.264, 0.536], 90% [0.22, 0.58], 99.74% [0.20052, 0.59948]; in u_Gamma width 0.6 about 0.6.
    A uniform quantile's Monte Carlo sd is sqrt(p (1 - p) / n_eff) x the width; the tolerance is
    four of them. The containment interval matches the region's own extent (its min-max)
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
        # 12 walkers (the default for three sampled coordinates) and the default step limit:
        # with the inert coordinate sampled, 8 walkers in 20,000 steps fall short of ESS 1,000.
        settings = SamplerSettings(ess=1000, min_draws=20_000)
        starts = choose_starts(prior, result, settings.walkers_for(3), 5)
        chain = ensemble_sampler(LogPosterior(prior), starts.unit, 12, 5, settings)
        self.assertTrue(chain.converged, chain.shortfalls)
        n_eff = float(chain.autocorrelation.ess.min())
        levels = (0.68, 0.90, 0.9974)
        draws = Draws(chain.chain, sampled_parameters(self.spec), result.ranges, inert=True)
        summary = summarise(draws, levels)
        searched = summary.parameters[:2]
        for entry, (low, high) in zip(searched, ((0.2, 0.6), (0.3, 0.9)), strict=True):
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
    one parameter, the minimum four walkers, four steps (16 proposals: each step moves each half
    of two walkers once)."""

    STARTS = [[0.2], [0.4], [0.6], [0.8]]
    SETTINGS = SamplerSettings(ess=1, min_draws=1, max_steps=4, chunk=4)

    def test_known_good_a_constant_log_prob_accepts_every_proposal(self):
        """A proposal is accepted when ln u < ln p(Y) - ln p(X_k), u uniform on [0, 1). With a
        constant ln p the right side is 0 exactly, and ln u < 0 for every u in [0, 1) (ln 0 =
        -inf): every proposal is accepted, 16 of 16, so the fraction is 1.0."""
        chain = ensemble_sampler(lambda X: np.zeros(len(X)), self.STARTS, 4, 0, self.SETTINGS)
        self.assertEqual(chain.steps, 4)
        self.assertEqual(chain.accepted, 1.0)

    def test_known_bad_a_log_prob_of_minus_infinity_accepts_none(self):
        """A log_prob finite (0) on its first call, the walkers' starts (a start without density is
        refused), and -inf on every later call, the proposals: the right side is -inf and ln u <
        -inf never holds, so no proposal is accepted, 0 of 16, and no walker moves; one
        evaluation per walker and step, each half's two in one call."""
        calls = []

        def first_call_only(X):
            calls.append(len(X))
            return np.zeros(len(X)) if len(calls) == 1 else np.full(len(X), -np.inf)

        chain = ensemble_sampler(first_call_only, self.STARTS, 4, 0, self.SETTINGS)
        self.assertEqual(chain.accepted, 0.0)
        self.assertEqual(calls, [4] + [2] * 8)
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
        with self.assertRaisesRegex(PosteriorError, "level 0.68"):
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
            ({"P": 2.5}, r"missing \['Q'\]"),
            ({"P": 2.5, "Q": 10.0, "Z": 1.0}, r"unknown \['Z'\]"),
            ({"P": 11.0, "Q": 10.0}, "truth P: 11.0"),
            ({"P": float("nan"), "Q": 10.0}, "truth P: nan"),
            ({"P": "x", "Q": 10.0}, "truth P: .*'x'"),
        ):
            with self.assertRaisesRegex(PosteriorError, fragment):
                summarise(self.draws(), truth=truth)
        for levels in ((0.5, 1.0), (0.5, 0.5), ()):
            with self.assertRaisesRegex(PosteriorError, re.escape(str(list(levels)))):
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
        with self.assertRaisesRegex(PosteriorError, "level 0.9"):
            classify(broken, 0.7, 0.5)


# The starts.


class TestStarts(DiscPosteriorCase):
    def test_known_good_distinct_non_implausible_starts(self):
        """The searched coordinates are distinct non-implausible sample points; the disc does not
        depend on the inert coordinate, so every start keeps its first uniform draw (none falls
        back)."""
        emulator, result = self.disc()
        prior = prior_region(emulator, self.training, self.fit, result)
        starts = choose_starts(prior, result, 8, 0)
        self.assertEqual(starts.unit.shape, (8, 3))
        self.assertEqual(np.unique(starts.unit[:, :2], axis=0).shape, (8, 2))
        r = np.hypot(starts.unit[:, 0] - 0.5, starts.unit[:, 1] - 0.5)
        self.assertTrue(np.all(r < RADIUS))
        sample = {tuple(point) for point in result.points[result.non_implausible]}
        self.assertTrue(all(tuple(point) in sample for point in starts.unit[:, :2]))
        self.assertTrue(np.all((starts.unit[:, 2] >= 0.0) & (starts.unit[:, 2] < 1.0)))
        self.assertEqual((starts.fell_back, starts.region_inert), (0, 0.25))

    def test_an_empty_region_starts_anywhere_in_the_box(self):
        emulator, result = self.disc(var_emu=0.01)
        prior = prior_region(emulator, self.training, self.fit, result)
        starts = choose_starts(prior, result, 8, 0)
        self.assertEqual(np.unique(starts.unit, axis=0).shape, (8, 3))
        self.assertTrue(starts.empty)

    def test_known_bad_too_few_distinct_starts_refused(self):
        """A sample of 16 holds about pi 0.09 x 16 = 4.5 disc points, fewer than 8 walkers."""
        emulator, result = self.disc(n=16)
        self.assertLess(result.count, 8)
        prior = prior_region(emulator, self.training, self.fit, result)
        with self.assertRaisesRegex(PosteriorError, "--n"):
            choose_starts(prior, result, 8, 0)

    def test_known_bad_sampler_refusals(self):
        def flat(unit):
            return np.zeros(len(unit))

        starts = np.random.default_rng(0).random((8, 2))
        with self.assertRaisesRegex(PosteriorError, "not distinct"):
            ensemble_sampler(flat, np.vstack([starts[:7], starts[:1]]), 8, 0)
        with self.assertRaisesRegex(PosteriorError, "--walkers"):
            ensemble_sampler(flat, starts[:3], 3, 0)
        with self.assertRaisesRegex(PosteriorError, "6 walkers"):
            ensemble_sampler(flat, starts, 6, 0)
        with self.assertRaisesRegex(PosteriorError, "8 start"):
            ensemble_sampler(lambda unit: np.full(len(unit), -np.inf), starts, 8, 0)
        for settings, fragment in (
            (SamplerSettings(burn_fraction=1.0), "found 1.0"),
            (SamplerSettings(ess=0), "--ess"),
            (SamplerSettings(max_steps=0), "--max-steps"),
        ):
            with self.assertRaisesRegex(PosteriorError, fragment):
                ensemble_sampler(flat, starts, 8, 0, settings)
        with self.assertRaisesRegex(PosteriorError, "--posterior-seed"):
            ensemble_sampler(flat, starts, 8, 2**32)


# The inert coordinate.


def inert_band_case(band, linear: bool):
    """Mean functions over a box region whose prior depends on the inert coordinate.

    Columns b0 and b1 (statistic s, weight 1e-12, so flat in log L) both take ``3 max(|u_Alpha -
    0.4| / 0.2, |u_Gamma - 0.6| / 0.3, e)``, where ``e`` is the inert coordinate's distance
    ``d = |u_Inert - 0.5|`` over ``band(u_Alpha)``, the half-width admitted there (0 for ``d =
    0``; 10, implausible, for ``d > 0`` where the band is 0). Both columns are equal, so the
    second-largest I is theirs whatever a third column gives: at the region's inert value 0.5 the
    region is the box [0.2, 0.6] x [0.3, 0.9], and with a sampled inert value a point is inside
    the prior exactly when it is in that box and ``d < band(u_Alpha)``. With ``linear`` a column
    g (statistic t, weight 1) has the mean ``(u_Inert - 0.5) / 0.1``, target 0 and S = 1 + 1e-10:
    log L is then a Gaussian of sd 0.1 in the inert coordinate."""

    def mean(X):
        box = np.maximum(np.abs(X[:, 0] - 0.4) / 0.2, np.abs(X[:, 1] - 0.6) / 0.3)
        half = np.asarray(band(X[:, 0]), dtype=np.float64) * np.ones(X.shape[0])
        d = np.abs(X[:, 3] - 0.5)
        with np.errstate(divide="ignore", invalid="ignore"):
            e = np.where(d == 0.0, 0.0, np.where(half > 0.0, d / half, 10.0))
        value = 3.0 * np.maximum(box, e)
        columns = [value, value]
        if linear:
            columns.append((X[:, 3] - 0.5) / 0.1)
        return np.column_stack(columns)

    return mean


class InertCase(AnalyticCase):
    """test_target_kinds' fixture spec, its inert control ``Inert`` (the emulator's last input)."""

    def setup_band(self, band, linear: bool, n: int = 2**12):
        columns = [column("b0"), column("b1")] + ([column("g", "t")] if linear else [])
        self.emulator = FakeEmulator(
            self.inputs, columns, inert_band_case(band, linear), [1.0] * len(columns), [0.0] * 3
        )
        self.data = training(
            self.inputs, [[0.5, 0.5, 0.5, 0.5]], np.full((1, len(columns)), FLOOR), columns
        )
        statistics = [("s", 1e-12, 0.0, [(c, 0.0, 0.0) for c in columns[:2]])]
        if linear:
            statistics.append(("t", 1.0, 0.0, [(columns[2], 0.0, 0.0)]))
        self.fit_ = weighted_fit(self.spec, statistics)
        self.result = region(self.emulator, self.data, self.fit_, n, 7, 20, 0.5)
        self.prior = prior_region(self.emulator, self.data, self.fit_, self.result)

    def sample_posterior(self, settings, walkers, seed):
        starts = choose_starts(self.prior, self.result, walkers, seed)
        chain = ensemble_sampler(LogPosterior(self.prior), starts.unit, walkers, seed, settings)
        draws = Draws(chain.chain, sampled_parameters(self.spec), self.result.ranges, inert=True)
        return starts, chain, summarise(draws)


class TestInertCoordinateSampled(InertCase):
    """Known-good: a likelihood and a region that do not depend on the inert coordinate (the band
    is the whole unit range, half-width 1, and no column g). Its posterior is then flat on [0,
    1], independent of the searched parameters: its 90% interval is [0.05, 0.95], width 0.90 (a
    uniform's quantiles, worked by hand), each end within 4 sqrt(p (1 - p) / n_eff) (a uniform's
    quantile has density 1), so the width within twice that; it is not constrained at 0.70; and
    its Pearson r with each searched parameter, whose sd is 1 / sqrt(n_eff) for independent
    draws, is below 4 / sqrt(n_eff). n_eff is the inert coordinate's own measured ESS."""

    def test_known_good_a_flat_inert_coordinate_is_uniform_and_unconstrained(self):
        self.setup_band(lambda ua: 1.0, linear=False)
        self.assertEqual(self.result.inert, 0.5)
        self.assertEqual(self.result.conditioned["u_Inert"], 0.5)  # the region conditions it
        settings = SamplerSettings(ess=1000, min_draws=20_000)
        starts, chain, summary = self.sample_posterior(settings, 12, 21)
        self.assertEqual(starts.fell_back, 0)
        self.assertTrue(chain.converged, chain.shortfalls)
        n_eff = float(chain.autocorrelation.ess[2])
        self.assertGreaterEqual(n_eff, 1000)
        self.assertEqual(summary.names, ("Alpha", "Gamma", "Inert"))
        self.assertEqual([entry.inert for entry in summary.parameters], [False, False, True])
        self.assertEqual(summary.inert_index, 2)
        self.assertEqual(summary.searched_names, ("Alpha", "Gamma"))
        inert = summary.parameters[2]
        # Its name, scale and range are the spec's inert control's (log on [0.1, 10] here), so
        # its intervals are on that scale: the unit interval [0.05, 0.95] is 10^(-1 + 2 u).
        control = self.spec.inert_control
        self.assertEqual((control.scale, control.range), ("log", (0.1, 10.0)))
        self.assertEqual((inert.name, inert.scale, inert.bounds), ("Inert", "log", (0.1, 10.0)))
        unit = inert.interval(0.90).unit
        assert_approx(
            inert.interval(0.90).physical, [10 ** (-1 + 2 * u) for u in unit], rel_tol=1e-12
        )
        self.assertIsNone(inert.non_implausible)
        tolerance = 4 * math.sqrt(0.05 * 0.95 / n_eff)
        low, high = inert.interval(0.90).unit
        assert_approx(low, 0.05, abs_tol=tolerance)
        assert_approx(high, 0.95, abs_tol=tolerance)
        assert_approx(inert.interval(0.90).width, 0.90, abs_tol=2 * tolerance)
        classes = classify(summary, 0.70, 0.5)
        self.assertEqual([c.name for c in classes], ["Alpha", "Gamma", "Inert"])
        cls = classes[2]
        self.assertTrue(cls.inert)
        self.assertFalse(cls.constrained)
        self.assertFalse(cls.degenerate)
        bound = 4 / math.sqrt(n_eff)
        self.assertEqual([name for name, _ in cls.abs_r], ["Alpha", "Gamma"])
        for name, r in cls.abs_r:
            self.assertLess(r, bound, name)
            assert_approx(r, abs(summary.correlation[2, summary.names.index(name)]), rel_tol=0)
        self.assertEqual(cls.as_json()["inert"], True)

    def test_the_region_is_unchanged(self):
        """The region still conditions the inert coordinate at its value: two regions at inert
        0.5 are equal sample for sample, and the posterior's prior samples it (it is not among
        the prior's conditioned inputs)."""
        self.setup_band(lambda ua: 1.0, linear=False)
        again = region(self.emulator, self.data, self.fit_, 2**12, 7, 20, 0.5)
        np.testing.assert_array_equal(again.points, self.result.points)
        np.testing.assert_array_equal(again.second, self.result.second)
        self.assertEqual(again.ranges, self.result.ranges)
        self.assertEqual(self.result.names, ("Alpha", "Gamma"))
        self.assertEqual(set(self.result.conditioned), {"u_SubSteps", "u_Inert"})
        self.assertEqual(set(self.prior.conditioned), {"u_SubSteps"})
        self.assertEqual(self.prior.inert_input, "u_Inert")


def admitted_band(ua):
    """The known-bad's band: half-width 0.5 t^2, t = (u_Alpha - 0.2) / 0.4 clipped to [0, 1], so
    a uniform draw is admitted with probability t^2: near u_Alpha = 0.2 almost never."""
    t = np.clip((np.asarray(ua) - 0.2) / 0.4, 0.0, 1.0)
    return 0.5 * t**2


class TestInertCoordinateConstrained(InertCase):
    """Known-bad: column g's mean depends linearly and strongly on the inert coordinate (a
    Gaussian of sd 0.1 in it), and the prior admits only ``|u_Inert - 0.5| < 0.5 t^2``
    (:func:`admitted_band`). The inert coordinate comes out constrained: a Gaussian of sd 0.1
    alone has a 90% width of 2 x 1.645 x 0.1 = 0.33, and the band only narrows it, so below 0.5.

    The starts' rule: a start falls back to the region's value 0.5 only when 21 uniform draws all
    miss its band, probability (1 - t^2)^21, about 0.19 averaged over t uniform; so with 24
    walkers some fall back but far from all. Every drawn value lies in its start's band (worked
    here from the band, not from the posterior), every fallen-back one is 0.5 exactly, and the
    drawn values span more than 0.3 of the unit range (the band's half-width reaches 0.5)."""

    def test_known_bad_a_responding_emulator_constrains_the_inert_coordinate(self):
        self.setup_band(admitted_band, linear=True)
        settings = SamplerSettings(ess=200, min_draws=20_000, max_steps=8_000)
        starts, chain, summary = self.sample_posterior(settings, 24, 4)
        inert = summary.parameters[2]
        self.assertTrue(inert.inert)
        self.assertLess(inert.interval(0.90).width, 0.5)
        [cls] = [c for c in classify(summary, 0.70, 0.5) if c.inert]
        self.assertTrue(cls.constrained)
        # The starts.
        unit, drawn = starts.unit, starts.drawn
        self.assertEqual(starts.fell_back, int(np.count_nonzero(~drawn)))
        self.assertGreater(starts.fell_back, 0)
        self.assertLess(starts.fell_back, 24)
        np.testing.assert_array_equal(unit[~drawn, 2], 0.5)
        band = admitted_band(unit[drawn, 0])
        self.assertTrue(np.all(np.abs(unit[drawn, 2] - 0.5) < band))
        self.assertGreater(float(np.ptp(unit[drawn, 2])), 0.3)
        record = starts.as_json()
        self.assertEqual(record["inert_fell_back"], starts.fell_back)
        self.assertEqual((record["inert_tries"], record["inert_region_value"]), (20, 0.5))
        self.assertIn("redrawn up to 20 times", record["rule"])

    def test_known_bad_most_starts_falling_back_is_refused(self):
        """A band of half-width 0.002 admits a draw with probability 0.004: a start falls back
        with probability 0.996^21 = 0.92, so more than half the 12 starts would share the inert
        value 0.5, a collapsed coordinate the move would barely leave: refused, naming the
        count and the remedy."""
        self.setup_band(lambda ua: 0.002, linear=False)
        with self.assertRaises(PosteriorError) as caught:
            choose_starts(self.prior, self.result, 12, 0)
        message = str(caught.exception)
        self.assertRegex(message, r"only \d of the 12 walkers")

    def planted(self, alphas):
        """The region with its sample replaced by points (u_Alpha in ``alphas``, u_Gamma 0.6),
        all marked non-implausible, so every one is a candidate start."""
        points = np.column_stack([alphas, np.full(len(alphas), 0.6)])
        return replace(
            self.result,
            points=points,
            non_implausible=np.ones(len(alphas), dtype=bool),
            count=len(alphas),
        )

    def test_the_half_rule_at_its_boundary(self):
        """Band 0 for u_Alpha < 0.4 (only the region's value 0.5 is admitted: a uniform draw is
        never exactly 0.5, so such a start always falls back) and 0.5 elsewhere (every draw is
        admitted). Twelve planted candidates, twelve walkers, so every candidate is a start: with
        6 below 0.4, 6 starts fall back and 6 keep a draw, half, accepted; with 7 below, 5 keep a
        draw, fewer than half, refused."""
        self.setup_band(lambda ua: np.where(ua < 0.4, 0.0, 0.5), linear=False)
        low, high = np.linspace(0.25, 0.35, 7), np.linspace(0.45, 0.55, 6)
        starts = choose_starts(self.prior, self.planted(np.r_[low[:6], high]), 12, 3)
        self.assertEqual(starts.fell_back, 6)
        np.testing.assert_array_equal(starts.drawn, starts.unit[:, 0] >= 0.4)
        with self.assertRaisesRegex(PosteriorError, "only 5 of the 12 walkers"):
            choose_starts(self.prior, self.planted(np.r_[low, high[:5]]), 12, 3)

    def test_too_few_candidates_are_counted_after_the_fallback(self):
        """Thirteen planted candidates: one outside the box (u_Alpha 0.9: no density even at the
        region's inert value, so unusable), five that only the fallback admits, seven that keep a
        draw. Twelve usable, counting the fallen-back five: 12 walkers start (5 falling back);
        13 are refused as too few, naming the 12 with a density. Counting only the drawn ones
        (7) would have refused 12."""
        self.setup_band(lambda ua: np.where(ua < 0.4, 0.0, 0.5), linear=False)
        alphas = np.r_[0.9, np.linspace(0.25, 0.35, 5), np.linspace(0.42, 0.58, 7)]
        starts = choose_starts(self.prior, self.planted(alphas), 12, 1)
        self.assertEqual((starts.unit.shape, starts.fell_back), ((12, 3), 5))
        self.assertNotIn(0.9, starts.unit[:, 0])
        with self.assertRaisesRegex(PosteriorError, "only 12 of the region's 13"):
            choose_starts(self.prior, self.planted(alphas), 13, 1)

    def test_the_starts_are_reproducible_for_a_seed(self):
        self.setup_band(admitted_band, linear=True)
        first = choose_starts(self.prior, self.result, 24, 4)
        again = choose_starts(self.prior, self.result, 24, 4)
        np.testing.assert_array_equal(first.unit, again.unit)
        np.testing.assert_array_equal(first.drawn, again.drawn)
        other = choose_starts(self.prior, self.result, 24, 5)
        self.assertFalse(np.array_equal(first.unit[:, 2], other.unit[:, 2]))


class TestInertTruthAndClassification(unittest.TestCase):
    """The inert row's truth is optional, and the inert coordinate never makes a searched
    parameter degenerate."""

    INERT = SimpleNamespace(name="Z", scale="linear", range=(0.0, 1.0))

    def draws(self):
        """P and Q as :class:`TestSummarise`'s draws, and Z (linear on [0, 1]) = P's unit
        coordinate / 10."""
        base = TestSummarise().draws()
        chain = np.concatenate([base.chain, base.chain[:, :, :1] / 10.0], axis=2)
        return Draws(chain, (LINEAR, LOG, self.INERT), None, inert=True)

    def test_known_good_a_truth_with_and_without_the_inert_coordinate(self):
        """Without Z the truth is accepted and Z's row records no truth (no q invented); with Z
        0.025 (unit 0.025; Z's draws are P's tenths, so Z < 0.025 exactly when P's unit
        coordinate is below 0.25: q = 50 / 200 on the whole chain and each half) its q is
        recorded like a searched parameter's."""
        summary = summarise(self.draws(), truth={"P": 2.5, "Q": 10.0})
        self.assertIsNone(summary.parameters[2].truth)
        self.assertIsNone(summary.parameters[2].as_json()["truth"])
        self.assertIsNotNone(summary.parameters[0].truth)
        summary = summarise(self.draws(), truth={"P": 2.5, "Q": 10.0, "Z": 0.025})
        z = summary.parameters[2].truth
        self.assertEqual((z.q, z.q_first, z.q_second), (0.25, 0.25, 0.25))

    def test_known_bad_the_inert_truth_is_still_checked(self):
        for truth, fragment in (
            ({"P": 2.5, "Q": 10.0, "Z": 2.0}, "truth Z: 2.0"),
            ({"P": 2.5, "Z": 0.5}, "missing \\['Q'\\]"),
            ({"P": 2.5, "Q": 10.0, "Y": 0.5}, "unknown \\['Y'\\]"),
        ):
            with self.assertRaisesRegex(PosteriorError, fragment):
                summarise(self.draws(), truth=truth)

    def test_known_good_the_inert_coordinate_never_makes_a_searched_one_degenerate(self):
        """P and Q independent uniform draws (2,000 each: r(P, Q) has sd 1 / sqrt(2000) = 0.022,
        far below 0.5) and Z = P exactly (r = 1). P is not degenerate through Z, and its max |r|
        is its r with Q alone; P and Q get exactly the classification a summary without Z gives
        them (the searched rows' correlation submatrix). Z is degenerate with partner P, and its
        |r| with each searched parameter is reported."""
        rng = np.random.default_rng(13)
        p, q = rng.random((500, 4)), rng.random((500, 4))
        chain = np.stack([p, q, p], axis=2)
        parameters = tuple(
            SimpleNamespace(name=name, scale="linear", range=(0.0, 1.0)) for name in "PQ"
        ) + (self.INERT,)
        summary = summarise(Draws(chain, parameters, None, inert=True))
        r_pq = abs(float(np.corrcoef(p.ravel(), q.ravel())[0, 1]))
        self.assertLess(r_pq, 0.1)
        a, b, z = classify(summary, 0.70, 0.5)
        self.assertEqual((a.degenerate, a.partners, b.degenerate), (False, (), False))
        assert_approx(a.max_abs_r, r_pq, rel_tol=1e-12)
        self.assertEqual([name for name, _ in a.abs_r], ["Q"])
        self.assertEqual((z.inert, z.degenerate, z.partners), (True, True, ("P",)))
        self.assertEqual([name for name, _ in z.abs_r], ["P", "Q"])
        assert_approx(dict(z.abs_r)["P"], 1.0, rel_tol=1e-12)
        without = summarise(Draws(chain[:, :, :2], parameters[:2]))
        for got, alone in zip((a, b), classify(without, 0.70, 0.5), strict=True):
            self.assertEqual(
                (got.constrained, got.degenerate, got.partners),
                (alone.constrained, alone.degenerate, alone.partners),
            )
            assert_approx(got.max_abs_r, alone.max_abs_r, rel_tol=1e-12)
            self.assertEqual(got.width, alone.width)


class TestPosteriorDocumentInvariant(unittest.TestCase):
    """posterior_document's check that the summary ends in its one inert row is an internal
    invariant (the summary is built from the sampled parameters, so no input reaches it): its
    violation is a RuntimeError, an internal failure (exit 2), never a PosteriorError, a refused
    input (exit 1)."""

    def test_known_bad_a_summary_without_its_inert_row_is_an_internal_failure(self):
        chain = np.random.default_rng(0).random((10, 4, 2))
        summary = summarise(Draws(chain, (LINEAR, LOG)))
        with self.assertRaises(RuntimeError) as caught:
            posterior_document(
                {}, Path("region.json"), "0" * 64, None, None, summary, None, None, "", 0.0
            )
        self.assertNotIsInstance(caught.exception, PosteriorError)
        self.assertIn("inert", str(caught.exception))


# The stop rule, the step limit and the stored draws.


def gate(rhat, steps=1000, walkers=56, tau=10.0) -> tuple[tuple, Chain]:
    """Two coordinates whose window is found with tau ``tau`` (10): at ``steps`` retained steps of
    ``walkers`` walkers the ESS is ``steps x walkers / 10`` (5,600 at the defaults, above the
    target 1,000) and the chain ``steps / 10`` tau long (100, above 50). Returns the shortfalls
    with the split R-hat ``rhat`` and a chain of those steps that records them."""
    correlation = Autocorrelation(
        tau=np.array([tau, 10.0]),
        window=np.array([50, 50]),
        window_found=np.array([True, True]),
        draws=steps * walkers,
        c=WINDOW_C,
    )
    short = shortfalls(correlation, 1000, np.asarray(rhat, dtype=np.float64), steps)
    chain = Chain(
        chain=np.broadcast_to(np.zeros((1, walkers, 2)), (steps, walkers, 2)),
        log_prob=np.zeros((steps, walkers)),
        steps=2 * steps,
        burn=steps,
        accepted=0.5,
        autocorrelation=correlation,
        shortfalls=short,
        settings=SamplerSettings(walkers=walkers, min_draws=1000),
        stopped="max_steps",
        rhat=np.asarray(rhat, dtype=np.float64),
    )
    return short, chain


class TestUnusableTau(unittest.TestCase):
    """A ``tau`` that is zero, negative (an anti-correlated chain estimates one) or not finite has
    no ESS or chain length to give: the ESS is 0 and the chain length not judged, and the
    coordinate is a shortfall that writes a document ``json`` accepts."""

    def test_known_bad_ess_is_zero_where_tau_is_not_finite_and_positive(self):
        correlation = Autocorrelation(
            tau=np.array([0.0, -0.2, math.nan, math.inf, 2.0]),
            window=np.zeros(5, dtype=int),
            window_found=np.ones(5, dtype=bool),
            draws=1000,
            c=WINDOW_C,
        )
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            ess = correlation.ess
            chain_taus = correlation.chain_taus(100)
        self.assertEqual(ess.tolist(), [0, 0, 0, 0, 500])
        self.assertTrue(np.isnan(chain_taus[:4]).all())
        self.assertEqual(chain_taus[4], 50)

    def check_shortfall(self, entry, tau):
        self.assertIn(ESS_SHORT, entry.kinds)
        self.assertEqual(entry.ess, 0.0)
        self.assertTrue(math.isnan(entry.chain_taus))
        self.assertIn(f"{tau:.4g}", entry.reason(1000))

    def test_known_bad_an_anticorrelated_chain_is_a_shortfall_with_no_negative_figure(self):
        chain = ar1(-0.6, 2000, 8, 5)
        correlation = autocorrelation(chain)
        self.assertLess(correlation.tau[0], 0)
        entry = shortfalls(correlation, 1000, None, 2000)[0]
        self.assertEqual(entry.index, 0)
        self.check_shortfall(entry, correlation.tau[0])

    def test_known_bad_a_zero_tau_is_a_shortfall_and_the_document_is_writable(self):
        short, chain = gate([1.0, 1.0], tau=0.0)
        self.assertEqual(short[0].index, 0)
        self.check_shortfall(short[0], 0.0)
        self.assertEqual([entry.index for entry in short], [0])
        convergence = convergence_json(chain, ("Alpha", "Inert"), 1)
        self.assertEqual(convergence["parameters"][0]["ess"], 0.0)
        self.assertIsNone(convergence["parameters"][0]["chain_taus"])
        with tempfile.TemporaryDirectory() as directory:
            write_posterior(Path(directory), {"convergence": convergence}, b"")
            self.assertTrue((Path(directory) / POSTERIOR_JSON).is_file())
            self.assertTrue((Path(directory) / POSTERIOR_NPZ).is_file())


class TestConvergenceGate(unittest.TestCase):
    """The convergence conditions on their own (:func:`shortfalls` given the split R-hat and the
    retained steps), on a correlation that meets the ESS target and the 50 tau length."""

    def test_known_bad_a_split_rhat_of_1_3_is_the_only_shortfall(self):
        short, chain = gate([1.3, 1.0])
        self.assertEqual([(entry.index, entry.kinds) for entry in short], [(0, (RHAT_SHORT,))])
        self.assertEqual(short[0].reason(1000), "split R-hat 1.3000 above 1.1")
        self.assertFalse(chain.converged)
        self.assertFalse(chain.draws_short)

    def test_known_good_a_split_rhat_of_1_05_converges(self):
        short, chain = gate([1.05, 1.0])
        self.assertEqual(short, ())
        self.assertTrue(chain.converged)

    def test_known_bad_an_unavailable_split_rhat_is_a_shortfall(self):
        short, chain = gate([math.nan, 1.0])
        self.assertEqual(
            [(entry.index, entry.kinds) for entry in short], [(0, (RHAT_UNAVAILABLE,))]
        )
        self.assertIn("split R-hat unavailable", short[0].reason(1000))
        self.assertFalse(chain.converged)

    def test_known_bad_a_chain_of_40_tau_is_short_by_its_length_only(self):
        """400 steps of 56 walkers: ESS 2,240 (above 1,000) and 22,400 draws (above the minimum
        1,000), but 40 tau."""
        short, chain = gate([1.0, 1.0], steps=400)
        self.assertEqual([entry.kinds for entry in short], [(LENGTH_SHORT,)] * 2)
        self.assertEqual(short[0].reason(1000), "chain length 40 tau, below 50 tau")
        self.assertFalse(chain.converged)
        self.assertFalse(chain.draws_short)

    def test_the_conditions_are_recorded(self):
        """posterior.json's settings record both thresholds and the checks' spacing, and each
        shortfall its kinds."""
        settings = SamplerSettings().as_json(3)
        self.assertEqual(
            (settings["min_chain_taus"], settings["rhat_max"], settings["check_factor"]),
            (50, 1.1, 1.25),
        )
        self.assertEqual(settings["max_stored_steps"], 30_000)
        self.assertIn("check_factor", settings["check_rule"])
        _, chain = gate([1.3, math.nan], steps=400)
        convergence = convergence_json(chain, ("Alpha", "Inert"), 1)
        self.assertEqual(
            convergence["shortfall"],
            [
                {
                    "name": "Alpha",
                    "reason": "chain length 40 tau, below 50 tau; split R-hat 1.3000 above 1.1",
                    "kinds": [LENGTH_SHORT, RHAT_SHORT],
                },
                {
                    "name": "Inert",
                    "reason": "chain length 40 tau, below 50 tau; split R-hat unavailable (half "
                    "of a walker's retained chain never moves, or fewer than 4 steps are "
                    "retained)",
                    "kinds": [LENGTH_SHORT, RHAT_UNAVAILABLE],
                },
            ],
        )
        self.assertEqual(convergence["stored_thinning"], 1)


def two_modes(X: np.ndarray) -> np.ndarray:
    """log p of two well separated Gaussians in two dimensions, masses 0.9 and 0.1, sd 0.5,
    centred 16 sd apart at (-4, 0) and (4, 0)."""
    first = -0.5 * np.sum((X - [-4.0, 0.0]) ** 2, axis=1) / 0.25 + math.log(0.9)
    second = -0.5 * np.sum((X - [4.0, 0.0]) ** 2, axis=1) / 0.25 + math.log(0.1)
    return np.logaddexp(first, second)


class TestTwoModes(unittest.TestCase):
    """Eight walkers started four in each mode of :func:`two_modes`, each half of the walkers in
    one mode. The move adds to a walker a multiple of the difference of two walkers of the other
    half, here two walkers of one mode, so it never jumps between the modes: none crosses, and the
    draws split 50/50 where the masses are 90/10. The ensemble-centred tau already rejects this
    chain (each walker sits about 4 sd from the ensemble mean, so no window is found within it);
    the split R-hat, a second and independent guard, rejects it too (about 8.5 here, the walkers'
    means disagreeing). Under 1 s on the development machine."""

    def test_known_bad_walkers_kept_in_their_modes_are_not_converged(self):
        rng = np.random.default_rng(1)
        starts = np.concatenate(
            [
                [-4.0, 0.0] + 0.5 * rng.normal(size=(4, 2)),
                [4.0, 0.0] + 0.5 * rng.normal(size=(4, 2)),
            ]
        )
        settings = SamplerSettings(walkers=8, ess=100, min_draws=1000, max_steps=4000)
        chain = ensemble_sampler(two_modes, starts, 8, 0, settings)
        side = chain.chain[:, :, 0] > 0
        self.assertTrue(np.all(side == side[0]))  # no walker ever changes mode
        self.assertEqual(float(side.mean()), 0.5)
        self.assertFalse(chain.converged)
        self.assertEqual(chain.stopped, "max_steps")
        short = {entry.index: entry for entry in chain.shortfalls}
        self.assertIn(RHAT_SHORT, short[0].kinds)
        self.assertIn("split R-hat", short[0].reason(100))
        self.assertGreater(float(chain.rhat[0]), RHAT_MAX)


def banana(X: np.ndarray) -> np.ndarray:
    """log p of a curved ridge: x ~ N(0, 1), y = x^2 + N(0, 0.3^2). No linear map undoes its
    curvature, so its tau is long for an ensemble move (about 86 steps at 56 walkers)."""
    x, y = X[:, 0], X[:, 1]
    return -0.5 * x**2 - 0.5 * ((y - x * x) / 0.3) ** 2


class TestStepLimit(unittest.TestCase):
    """The stop rule on :func:`banana` with 56 walkers (4 x 14, the posterior's walkers for 13
    searched parameters and the inert coordinate), the ESS target 1,000 and a minimum of 1,000
    draws. With half the steps retained the ESS reaches 1,000 at ``2,000 tau / 56``, about 36 tau
    of steps (18 retained), and 50 tau retained needs 100 tau of steps: the chain length binds
    first. Measured on the development machine: tau about 86, converged at 9,500 steps (55 tau
    retained) in about 0.5 s; on the ESS alone (the length rule set to 0) it would stop at 3,500
    steps, 29 tau."""

    WALKERS = 56
    SETTINGS = SamplerSettings(walkers=WALKERS, ess=1000, min_draws=1000, max_steps=100_000)

    def run_ridge(self, settings=SETTINGS) -> Chain:
        rng = np.random.default_rng(100)
        x = rng.normal(0.0, 1.0, self.WALKERS)
        starts = np.column_stack([x, x * x + rng.normal(0.0, 0.3, self.WALKERS)])
        return ensemble_sampler(banana, starts, self.WALKERS, 0, settings)

    def test_known_good_the_chain_length_binds_and_converges(self):
        chain = self.run_ridge()
        self.assertEqual(chain.stopped, "converged", chain.shortfalls)
        self.assertTrue(chain.converged)
        tau = float(chain.autocorrelation.tau.max())
        self.assertTrue(50 < tau < 1_000, tau)  # the precondition: a long tau
        self.assertGreaterEqual(chain.chain.shape[0], MIN_CHAIN_TAUS * tau)
        self.assertLessEqual(float(split_rhat(chain.chain).max()), RHAT_MAX)
        self.assertTrue(np.all(chain.autocorrelation.ess >= 1000), chain.autocorrelation.ess)
        with mock.patch.object(posterior_module, "MIN_CHAIN_TAUS", 0):
            early = self.run_ridge()
        self.assertEqual(early.stopped, "converged")
        self.assertLess(early.steps, chain.steps)
        self.assertLess(
            early.chain.shape[0], MIN_CHAIN_TAUS * float(early.autocorrelation.tau.max())
        )

    def test_known_bad_a_chain_shorter_than_50_tau_is_not_converged(self):
        """Stopped at the steps where the ESS alone would have converged: the ESS target and the
        minimum draws are met, the split R-hat too, and the chain-length shortfall is the only
        one, named as such. The projected need is the 50 tau_max retained of the length rule,
        over the retained half."""
        with mock.patch.object(posterior_module, "MIN_CHAIN_TAUS", 0):
            early = self.run_ridge()
        chain = self.run_ridge(replace(self.SETTINGS, max_steps=early.steps))
        self.assertEqual((chain.stopped, chain.steps), ("max_steps", early.steps))
        self.assertFalse(chain.converged)
        self.assertFalse(chain.draws_short)
        self.assertTrue(np.all(chain.autocorrelation.ess >= 1000), chain.autocorrelation.ess)
        self.assertTrue(chain.shortfalls)
        for entry in chain.shortfalls:
            self.assertEqual(entry.kinds, (LENGTH_SHORT,))
            self.assertRegex(entry.reason(1000), r"^chain length [0-9.]+ tau, below 50 tau$")
        tau_max = float(chain.autocorrelation.tau.max())
        self.assertEqual(chain.projected, math.ceil(50 * tau_max / 0.5))

    def test_checks_are_spaced_geometrically_on_views_of_the_chain(self):
        """A chain that never converges (its minimum draws out of reach) is checked after its
        first chunk, then at the end of the first chunk at least 1.25 times the steps of the last
        check and a chunk after it, and at the step limit, a scheduled check within one chunk of
        the limit skipped: at a limit of 10,000 the check at 9,500 stays (a chunk before it), at
        9,501 it is skipped, so no two checks are closer than a chunk. Every check analyses a
        view of the chain, never a copy (the retained steps are steps less the burned half,
        rounded down)."""
        common = [500, 1000, 1500, 2000, 2500, 3500, 4500, 6000, 7500]
        for max_steps, expected in (
            (10_000, [*common, 9500, 10_000]),
            (9_501, [*common, 9501]),
        ):
            with self.subTest(max_steps=max_steps):
                settings = SamplerSettings(walkers=8, ess=10, min_draws=10**9, max_steps=max_steps)
                checked = []

                def spy(chain, *args, checked=checked, **kwargs):
                    checked.append((chain.shape[0], chain.flags.owndata, chain.base is not None))
                    return autocorrelation(chain, *args, **kwargs)

                starts = np.random.default_rng(2).normal(size=(8, 2))
                with mock.patch.object(posterior_module, "autocorrelation", side_effect=spy):
                    chain = ensemble_sampler(
                        lambda X: -0.5 * np.sum(X * X, axis=1), starts, 8, 0, settings
                    )
                self.assertEqual(
                    [length for length, _, _ in checked], [s - s // 2 for s in expected]
                )
                self.assertGreaterEqual(min(np.diff(expected)), settings.chunk)
                self.assertTrue(all(not owned and view for _, owned, view in checked), checked)
                self.assertEqual((chain.stopped, chain.steps), ("max_steps", max_steps))

    def test_the_draws_survive_the_buffers_growth(self):
        """The same seed run to a limit of 5,000 steps in one chunk (one allocation, no growth)
        and in the default chunks of 500 (buffers grown from 500 to 1,000, 2,000, 4,000 and
        5,000): with nothing burned, so the whole chain is retained, and draws out of reach so
        both stop at the limit, the chains and log posteriors are equal step for step."""
        starts = np.random.default_rng(4).normal(size=(8, 2))
        settings = SamplerSettings(
            walkers=8, ess=10, min_draws=10**9, max_steps=5_000, burn_fraction=0.0
        )
        runs = [
            ensemble_sampler(
                lambda X: -0.5 * np.sum(X * X, axis=1), starts, 8, 0, replace(settings, chunk=chunk)
            )
            for chunk in (5_000, CHUNK_STEPS)
        ]
        whole, grown = runs
        self.assertEqual((whole.chain.shape[0], grown.chain.shape[0]), (5_000, 5_000))
        np.testing.assert_array_equal(grown.chain, whole.chain)
        np.testing.assert_array_equal(grown.log_prob, whole.log_prob)

    def test_a_huge_step_limit_allocates_only_what_it_runs(self):
        """A step limit of 10**12 (which a buffer for the whole limit could not hold) on a
        Gaussian that converges within a few thousand steps: the sampler allocates as the chain
        grows, so it converges without error, and its chain matches the same run under a
        limit of 100,000 draw for draw."""
        starts = np.random.default_rng(3).normal(size=(8, 2))

        def gaussian(X):
            return -0.5 * np.sum(X * X, axis=1)

        chains = [
            ensemble_sampler(
                gaussian,
                starts,
                8,
                0,
                SamplerSettings(walkers=8, ess=100, min_draws=1000, max_steps=limit),
            )
            for limit in (10**12, 100_000)
        ]
        huge, small = chains
        self.assertEqual(huge.stopped, "converged", huge.shortfalls)
        self.assertEqual(huge.steps, small.steps)
        np.testing.assert_array_equal(huge.chain, small.chain)


class TestFlatBox(unittest.TestCase):
    """The posterior's kind of target at its size: a flat 14-D unit box (``-inf`` outside), 56
    walkers. The stretch move's tau there is about 5,500 steps, so it needs about 550,000 steps to
    converge; the move's tau must be at least five times lower (measured about 160, converging under
    the default stop rule at 19,000 steps in about 2 s)."""

    def test_known_good_tau_five_times_below_the_stretch_moves(self):
        def flat(X):
            return np.where(np.all((X >= 0.0) & (X <= 1.0), axis=1), 0.0, -np.inf)

        starts = np.random.default_rng(0).random((56, 14))
        settings = SamplerSettings(min_draws=1, max_steps=40_000)
        chain = ensemble_sampler(flat, starts, 56, 0, settings)
        self.assertEqual(chain.stopped, "converged", chain.shortfalls)
        self.assertLess(float(chain.autocorrelation.tau.max()), 5_500 / 5)


class TestStoredThinning(unittest.TestCase):
    """``posterior-draws.npz`` stores at most 30,000 retained steps, every k-th with ``k =
    ceil(retained / 30,000)``, the chain and its log posterior taking the same steps."""

    @staticmethod
    def chain_of(steps, walkers=2, dimension=1) -> Chain:
        values = np.arange(steps * walkers * dimension, dtype=np.float64)
        correlation = Autocorrelation(
            np.ones(dimension), np.ones(dimension, dtype=np.int64), np.ones(dimension, bool), 1, 5.0
        )
        return Chain(
            chain=values.reshape(steps, walkers, dimension),
            log_prob=-values[: steps * walkers].reshape(steps, walkers),
            steps=2 * steps,
            burn=steps,
            accepted=0.5,
            autocorrelation=correlation,
            shortfalls=(),
            settings=SamplerSettings(),
            stopped="converged",
        )

    def test_known_good_every_kth_step_of_the_chain_and_its_log_posterior(self):
        summary = SimpleNamespace(pairs=(), histograms=np.zeros((0, 2, 2)))
        for steps, k in ((30_000, 1), (30_001, 2), (61_000, 3)):
            with self.subTest(steps=steps):
                chain = self.chain_of(steps)
                self.assertEqual(chain.stored_thinning, k)
                stored = np.load(io.BytesIO(posterior_npz_bytes(chain, summary)))
                self.assertLessEqual(stored["chain"].shape[0], MAX_STORED_STEPS)
                np.testing.assert_array_equal(stored["chain"], chain.chain[::k])
                np.testing.assert_array_equal(stored["log_prob"], chain.log_prob[::k])
                self.assertEqual(convergence_json(chain, ("Alpha",))["stored_thinning"], k)

    def test_the_draws_file_at_the_default_limit_from_shapes(self):
        """At 300,000 steps half are retained, 150,000, stored every 5th: 30,000 steps of 56
        walkers and 14 coordinates, 188,160,000 bytes of chain (and 13,440,000 of log posterior),
        as a chain retaining 30,000 steps stored before."""
        retained = int(DEFAULT_MAX_STEPS * (1 - DEFAULT_BURN))
        chain = replace(
            self.chain_of(1),
            chain=np.broadcast_to(np.zeros((1, 56, 14)), (retained, 56, 14)),
        )
        k = chain.stored_thinning
        stored = len(range(0, retained, k))
        self.assertEqual((retained, k, stored), (150_000, 5, 30_000))
        self.assertEqual(stored * 56 * 14 * 8, 188_160_000)
        self.assertLessEqual(stored * 56 * 14 * 8, 190_000_000)
        self.assertEqual(stored * 56 * 8, 13_440_000)


# The command.


class TestPosteriorCommand(RegionCommandCase):
    """``region --posterior`` on test_validation's fixture store (two searched parameters and the
    inert coordinate, so 12 walkers by default) with the wide fit definition (the whole box
    non-implausible)."""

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
            (settings["walkers"], settings["ess_target"], settings["min_draws"]), (12, 20, 400)
        )
        self.assertEqual(
            (settings["walkers_default"], settings["sampled_coordinates"]),
            ("4 x the sampled coordinates", 3),
        )
        self.assertEqual((settings["max_steps"], settings["posterior_seed"]), (300, 5))
        self.assertEqual(
            (settings["burn_fraction"], settings["move"]), (0.5, "differential_evolution")
        )
        self.assertEqual(
            (settings["min_chain_taus"], settings["rhat_max"], settings["check_factor"]),
            (50, 1.1, 1.25),
        )
        self.assertEqual(document["levels"], [0.68, 0.9, 0.9974])
        self.assertFalse(document["region_empty"])
        self.assertIn("unweighted", document["likelihood"])
        self.assertIn("piecewise constant", document["likelihood_noise"])
        self.assertIn("flat in log10", document["prior"])
        npz = path.parent / POSTERIOR_NPZ
        self.assertEqual(document["npz"]["sha256"], sha256_bytes(npz.read_bytes()))
        convergence = document["convergence"]
        chain = np.load(npz)["chain"]
        self.assertEqual(chain.shape, (convergence["retained_steps"], 12, 3))
        self.assertEqual(convergence["retained_draws"], chain.shape[0] * 12)
        self.assertEqual(convergence["stored_thinning"], 1)
        for entry in convergence["shortfall"]:
            self.assertTrue(entry["kinds"], entry)
        self.assertEqual(
            [(p["name"], p["inert"]) for p in convergence["parameters"]],
            [("Alpha", False), ("Gamma", False), ("Inert", True)],
        )
        self.assertEqual(document["truth"]["sha256"], sha256_bytes(truth.read_bytes()))
        searched, inert = (
            document["summary"]["parameters"][:2],
            document["summary"]["parameters"][2],
        )
        for entry in searched:
            check = entry["truth"]
            for key in ("q", "q_first_half", "q_second_half"):
                self.assertTrue(0.0 <= check[key] <= 1.0, check)
            self.assertIn(check["split_half"], (AGREE, SPLIT))
            self.assertEqual(len(entry["intervals"]), 3)
        # The truth gives no inert value: its row records none, no q invented.
        self.assertEqual((inert["name"], inert["inert"], inert["truth"]), ("Inert", True, None))
        self.assertIn("posterior: 12 walkers", out)
        self.assertIn("truth Alpha 0.05: q", out)
        self.assertIn("first half", out)
        self.assertIn("levels: 0.68, 0.9, 0.9974", out)
        self.assertIn(f"wrote {path}", out)
        self.assertEqual(len(document["starts"]["unit"]), 12)
        self.assertEqual({len(start) for start in document["starts"]["unit"]}, {3})

    def test_known_good_format_2_round_trips(self):
        """The written posterior.json is format 2 and its layout reads back: ``searched`` the
        searched parameters, ``inert`` the inert coordinate's name, input and column (the last),
        ``sampled`` both in the chain's order, ``conditioned`` SubSteps only (region.json still
        conditions the inert coordinate), the summary's rows the searched names then the inert
        one, marked, which the report rebuilds unchanged; the starts' inert draws recorded."""
        status, _, err = self.region("--posterior", *self.QUICK, fit=self.wide_path)
        self.assertEqual(status, 0, err)
        [path] = self.posterior_files()
        document = json.loads(path.read_text())
        region_document = json.loads((path.parent / REGION_JSON).read_text())
        refuse_format(document, path, PosteriorError)  # accepted
        self.assertEqual(document["format_version"], 2)
        self.assertEqual(document["searched"], ["Alpha", "Gamma"])
        self.assertEqual(
            {k: document["inert"][k] for k in ("name", "input", "column", "region_value")},
            {"name": "Inert", "input": "u_Inert", "column": 2, "region_value": 0.5},
        )
        self.assertEqual(document["sampled"], ["Alpha", "Gamma", "Inert"])
        self.assertEqual(set(document["conditioned"]), {"u_SubSteps"})
        self.assertEqual(set(region_document["conditioned"]), {"u_SubSteps", "u_Inert"})
        self.assertIn("outside the region's ranges", document["region_reach"])
        self.assertIn("sampled inert coordinate", document["prior_support"])
        rows = document["summary"]["parameters"]
        self.assertEqual(
            [(r["name"], r["inert"]) for r in rows],
            [("Alpha", False), ("Gamma", False), ("Inert", True)],
        )
        rebuilt = posterior_module.summary_of(document, path)
        self.assertEqual(rebuilt.names, ("Alpha", "Gamma", "Inert"))
        self.assertEqual(rebuilt.inert_index, 2)
        for entry, row in zip(rebuilt.parameters, rows, strict=True):
            self.assertEqual(entry.intervals[1].unit, tuple(row["intervals"][1]["unit"]))
        starts = document["starts"]
        self.assertEqual(starts["inert_fell_back"], starts["inert_drawn"].count(False))
        self.assertEqual(starts["inert_tries"], 20)
        self.assertIn("inert coordinate drawn uniformly on [0, 1]", starts["rule"])
        document["format_version"] = 1
        with self.assertRaisesRegex(PosteriorError, "format version 1"):
            refuse_format(document, path, PosteriorError)

    def test_known_good_convergence_diagnostics_and_a_posterior_without_them(self):
        """posterior.json (format 2) records the estimator and, per sampled coordinate, its split
        R-hat and its retained steps over tau, recomputed here from the stored chain; the printed
        line of each coordinate gives the same split R-hat. The same document with those fields
        deleted is read by the benchmark's loader and by the report as before: the same
        records, chain and report, apart from the posterior file's SHA-256. With the stop rule's
        fields deleted too (its thresholds, the checks' spacing, the stored thinning and each
        shortfall's kinds: a posterior written before the rule), both still read it, and the
        report differs only in its posterior line, which gives each shortfall as an ESS figure,
        as it did."""
        status, out, err = self.region("--posterior", *self.QUICK, fit=self.wide_path)
        self.assertEqual(status, 0, err)
        [path] = self.posterior_files()
        document = json.loads(path.read_text())
        self.assertEqual(document["format_version"], FORMAT_VERSION)
        self.assertEqual(FORMAT_VERSION, 2)
        convergence = document["convergence"]
        self.assertIn("ensemble mean", convergence["estimator"])
        self.assertIn("split potential scale reduction factor", convergence["estimator"])
        chain = np.load(path.parent / POSTERIOR_NPZ)["chain"]
        rhat = split_rhat(chain)
        tau = autocorrelation(chain).tau
        for d, entry in enumerate(convergence["parameters"]):
            assert_approx(entry["rhat"], float(rhat[d]), rel_tol=1e-12)
            assert_approx(entry["tau"], float(tau[d]), rel_tol=1e-12)
            assert_approx(entry["chain_taus"], chain.shape[0] / float(tau[d]), rel_tol=1e-12)
            label = "Inert (inert coordinate)" if entry["inert"] else entry["name"]
            self.assertIn(
                f"  {label}: ESS {entry['ess']:.0f} (tau {entry['tau']:.4g}), split R-hat "
                f"{entry['rhat']:.4f}; mean ",
                out,
            )

        spec = load_calibration_spec(self.spec_path, self.root)
        fit = load_fit_definition(self.wide_path, spec)

        def read(moved):
            """The benchmark's records and the report (Markdown and report.json), each written
            to the same --out (the last one moved aside), the digests that differ only because
            posterior.json's bytes do replaced by placeholders."""
            with StoreLock(self.store):
                region, posterior = benchmark_module.load_region_inputs(
                    path.parent, spec, fit, self.emulator_id
                )
            out = self.root / "report"
            if out.exists():
                out.rename(self.root / moved)
            lines = []
            status = report_module.report_command(
                self.spec_path,
                self.root,
                self.wide_path,
                out=out,
                region=path.parent,
                report=lines.append,
            )
            self.assertEqual(status, 0, lines)
            listing = (out / "report.json").read_bytes()
            text = (out / "report.md").read_text().replace(sha256_bytes(listing), "<report.json>")
            report = (text, listing.decode())
            report = tuple(t.replace(posterior.sha256, "<posterior.json>") for t in report)
            return region, posterior, report

        region_before, before, report_before = read(None)
        del convergence["estimator"]
        for entry in convergence["parameters"]:
            del entry["rhat"], entry["chain_taus"]
        path.write_text(json.dumps(document, indent=2))
        region_after, after, report_after = read("report-before")
        self.assertNotEqual(before.sha256, after.sha256)
        self.assertEqual(region_after, region_before)
        self.assertEqual(after.document, document)
        np.testing.assert_array_equal(after.chain, before.chain)
        self.assertEqual(
            (after.draws_path, after.draws_sha256, after.levels),
            (before.draws_path, before.draws_sha256, before.levels),
        )
        self.assertIn("Posterior: ", report_after[0])  # the convergence block is read
        self.assertEqual(report_after, report_before)

        for key in ("check_factor", "check_rule", "min_chain_taus", "rhat_max", "max_stored_steps"):
            del document["settings"][key]
        del convergence["stored_thinning"]
        self.assertTrue(convergence["shortfall"])  # the quick chain is short
        for entry in convergence["shortfall"]:
            del entry["kinds"]
        path.write_text(json.dumps(document, indent=2))
        region_older, older, report_older = read("report-after")
        self.assertEqual(region_older, region_before)
        self.assertEqual(older.document, document)
        np.testing.assert_array_equal(older.chain, before.chain)

        def posterior_line(text):
            [line] = [line for line in text.splitlines() if line.startswith("Posterior: ")]
            return line, text.replace(line, "<posterior line>")

        line_before, rest_before = posterior_line(report_before[0])
        line_older, rest_older = posterior_line(report_older[0])
        self.assertEqual(rest_older, rest_before)
        self.assertNotEqual(line_older, line_before)
        for entry in convergence["shortfall"]:
            self.assertIn(f"short of it: `{entry['name']}` ESS ", line_older)
        self.assertNotIn("R-hat", line_older)

        # A coordinate whose split R-hat is unavailable (one walker of Alpha never moves) prints
        # as such; the others print their value.
        still = chain.copy()
        still[:, 3, 0] = still[0, 3, 0]
        correlation = autocorrelation(still)
        record = Chain(
            chain=still,
            log_prob=np.zeros(still.shape[:2]),
            steps=2 * still.shape[0],
            burn=still.shape[0],
            accepted=0.5,
            autocorrelation=correlation,
            shortfalls=shortfalls(correlation, 20),
            settings=SamplerSettings(walkers=12, ess=20, min_draws=400, max_steps=300),
            stopped="max_steps",
        )
        summary = summarise(Draws(still, sampled_parameters(spec), inert=True))
        lines = []
        report_posterior(record, summary, SimpleNamespace(empty=False), lines.append)
        rhat = split_rhat(still)
        self.assertTrue(np.isnan(rhat[0]) and np.all(np.isfinite(rhat[1:])), rhat)
        printed = "\n".join(lines)
        self.assertIn(
            f"  Alpha: ESS {correlation.ess[0]:.0f} (tau {correlation.tau[0]:.4g}), split R-hat "
            "unavailable; mean ",
            printed,
        )
        self.assertIn(
            f"  Gamma: ESS {correlation.ess[1]:.0f} (tau {correlation.tau[1]:.4g}), "
            f"split R-hat {rhat[1]:.4f}; mean ",
            printed,
        )

    def test_known_good_a_truth_file_giving_the_inert_coordinate(self):
        """The command-level pair of the truth without an inert value (the test above): a truth
        file giving Alpha, Gamma and the inert control Inert (2.0, inside its declared log range
        [0.1, 10]) is read through read_truth with the spec's inert control. posterior.json's
        truth values hold Inert with 2.0, the inert summary row has its q fields (each in [0,
        1]), and the printed truth line names it."""
        truth = self.write({"Alpha": 0.05, "Gamma": 0.3, "Inert": 2.0}, "truth.yaml")
        status, out, err = self.region(
            "--posterior", *self.QUICK, "--truth", str(truth), fit=self.wide_path
        )
        self.assertEqual(status, 0, err)
        [path] = self.posterior_files()
        document = json.loads(path.read_text())
        self.assertEqual(document["truth"]["values"], {"Alpha": 0.05, "Gamma": 0.3, "Inert": 2.0})
        row = document["summary"]["parameters"][2]
        self.assertEqual(
            (row["name"], row["inert"], row["searched_range"]), ("Inert", True, [0.1, 10.0])
        )
        check = row["truth"]
        self.assertEqual(check["physical"], 2.0)
        assert_approx(check["unit"], (math.log10(2.0) + 1) / 2, rel_tol=1e-12)
        for key in ("q", "q_first_half", "q_second_half"):
            self.assertTrue(0.0 <= check[key] <= 1.0, check)
        self.assertIn(check["split_half"], (AGREE, SPLIT))
        self.assertIn("truth Inert 2: q", out)

    def test_known_bad_an_inert_truth_outside_its_range_is_refused(self):
        """The rule a searched value meets applies to the inert one: a finite number inside its
        declared range (check_truth). Inert 20.0, above its range [0.1, 10], is refused, exit 1,
        before the region is computed, naming the value and the range; nothing is written."""
        truth = self.write({"Alpha": 0.05, "Gamma": 0.3, "Inert": 20.0}, "truth.yaml")
        with mock.patch.object(region_module, "region", side_effect=AssertionError("computed")):
            status, _, err = self.region("--posterior", "--truth", str(truth), fit=self.wide_path)
        self.assertEqual(status, 1, err)
        self.assertIn("truth Inert: 20.0", err)
        self.assertIn("[0.1, 10]", err)
        self.assertEqual(self.region_files(), [])

    def test_known_bad_walkers_below_twice_the_sampled_coordinates(self):
        """Two searched parameters and the inert coordinate: 5 walkers (enough for twice the
        searched parameters alone) are refused before the region is computed, naming the 3
        sampled coordinates; 6, exactly twice, are accepted."""
        with mock.patch.object(region_module, "region", side_effect=AssertionError("computed")):
            status, _, err = self.region("--posterior", "--walkers", "5", fit=self.wide_path)
        self.assertEqual(status, 1, err)
        self.assertIn("--walkers", err)
        self.assertIn("3 sampled coordinate(s)", err)
        status, _, err = self.region(
            "--posterior", "--walkers", "6", *self.QUICK, fit=self.wide_path
        )
        self.assertEqual(status, 0, err)

    def test_known_bad_a_step_limit_is_a_shortfall_still_exiting_0(self):
        status, out, err = self.region(
            "--posterior", "--max-steps", "4", "--posterior-seed", "1", fit=self.wide_path
        )
        self.assertEqual(status, 0, err)
        self.assertIn("shortfall: Alpha", out)
        self.assertIn("shortfall: Gamma", out)
        self.assertIn("shortfall: Inert", out)
        self.assertIn("200000", out)
        self.assertRegex(out, r"posterior: 4 steps; largest tau [0-9.]+.*; projected need about")
        self.assertRegex(out, r"not converged at the step limit 4: .* cannot be extended")
        [path] = self.posterior_files()
        convergence = json.loads(path.read_text())["convergence"]
        self.assertEqual((convergence["stopped"], convergence["converged"]), ("max_steps", False))
        self.assertEqual([e["name"] for e in convergence["shortfall"]], ["Alpha", "Gamma", "Inert"])

    def test_known_bad_refusals_before_the_sample_is_computed(self):
        """Each exits 1 without computing the region (region() never called) or writing a file."""
        missing = self.write({"Alpha": 0.05}, "missing.yaml")
        cases = (
            (("--ess", "5"), "--ess"),
            (("--truth", str(missing)), "--truth"),
            (("--posterior", "--walkers", "3"), "--walkers"),
            (("--posterior", "--posterior-seed", str(2**32)), "--posterior-seed"),
            (("--posterior", "--truth", str(missing)), "missing ['Gamma']"),
            (
                ("--posterior", "--truth", str(self.root / "absent.yaml")),
                str(self.root / "absent.yaml"),
            ),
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
        self.assertIn("--n", err)
        self.assertEqual(self.region_files(), [])

    def test_usage_mistakes_exit_2_and_usage_text(self):
        for arguments in (("--posterior", "--walkers", "0"), ("--posterior", "--ess", "-1")):
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as caught:
                    cli.main(["region", "--spec", "s", "--fit", "f", "--emulator", "e", *arguments])
            self.assertEqual(caught.exception.code, 2)


class TestOneSidedPosteriorCommand(RegionCommandCase):
    """``region --posterior`` with the wide fit, with frac declared ``upper``, and with mf declared
    ``upper`` but masked only at its two bins the emulator does not support (every column of the
    sole sensed statistic dropped). Of region.json's usable columns only a sensed statistic's carry
    ``sense``; posterior.json's settings record the senses of the statistics whose columns entered
    the likelihood, and its likelihood statement gains the one-sided sentence only then."""

    QUICK = ("--ess", "20", "--min-draws", "400", "--max-steps", "300")

    def test_the_senses_are_recorded_only_for_statistics_in_the_likelihood(self):
        sensed = wide_fit()
        sensed["statistics"][1]["sense"] = "upper"
        dropped = wide_fit()
        dropped["statistics"][0].update(sense="upper", mask={"centres": [9.15, 9.25]})
        one_sided = f"{LIKELIHOOD_NOTE}. {CENSORED_NOTE}"
        cases = (
            (self.wide_path, [("mf", None)], {}, LIKELIHOOD_NOTE),
            (self.write(sensed, "upper.yaml"), [("mf", None)], {"frac": "upper"}, one_sided),
            (self.write(dropped, "dropped.yaml"), [], {}, LIKELIHOOD_NOTE),
        )
        for fit_path, mf, senses, likelihood in cases:
            with self.subTest(fit=fit_path.name):
                status, out, err = self.region("--posterior", *self.QUICK, fit=fit_path)
                self.assertEqual(status, 0, err)
                identity = load_fit_definition(fit_path, self.spec).identity
                [directory] = [
                    path.parent
                    for path in (self.store / REGIONS).glob(f"*/{POSTERIOR_JSON}")
                    if json.loads(path.read_text())["fit_definition"]["identity"] == identity
                ]
                region_document = json.loads((directory / REGION_JSON).read_text())
                columns = region_document["masked_columns"]["columns"]
                frac = senses.get("frac")
                self.assertEqual(
                    [(c["statistic"], c.get("sense")) for c in columns],
                    mf + [("frac", frac)] * 2,
                )
                document = json.loads((directory / POSTERIOR_JSON).read_text())
                self.assertEqual(document["settings"].get("senses", {}), senses)
                self.assertEqual("senses" in document["settings"], bool(senses))
                self.assertEqual(document["likelihood"], likelihood)


class TestSearchedSummary(unittest.TestCase):
    def test_known_good_the_inert_row_and_its_correlations_dropped_exactly(self):
        """A summary of three searched parameters and the inert one, rebuilt from its document:
        the searched summary has the three searched rows, unchanged, and the leading 3 x 3 block
        of the correlation matrix, equal to it exactly."""
        rng = np.random.default_rng(5)
        chain = rng.random((40, 8, 4))
        chain[:, :, 3] = 0.5 * chain[:, :, 0] + 0.5 * chain[:, :, 3]
        parameters = tuple(
            SimpleNamespace(name=name, scale="linear", range=(0.0, 1.0)) for name in "ABCZ"
        )
        summary = summarise(Draws(chain, parameters, None, inert=True), (0.68, 0.9))
        document = json.loads(json.dumps({"summary": summary.as_json()}))
        rebuilt = posterior_module.summary_of(document, "posterior.json")
        searched = posterior_module.searched_summary(rebuilt)
        self.assertEqual(searched.names, ("A", "B", "C"))
        self.assertEqual(searched.parameters, rebuilt.parameters[:3])
        self.assertTrue(np.array_equal(searched.correlation, rebuilt.correlation[:3, :3]))
        self.assertTrue(np.array_equal(rebuilt.correlation, summary.correlation))


class TestReadPosterior(BenchmarkCase):
    """:func:`posterior.read_posterior`, the one reader of ``posterior.json``."""

    def copy(self, index: int, change) -> Path:
        """A copy of the fixture's region directory whose posterior is changed by ``change`` (a
        function of the document and the stored chain that may return a new chain, whose SHA-256
        the document then records, or what :func:`fixtures.write_row` writes instead)."""
        directory = self.base / f"case-{index}"
        shutil.copytree(self.region, directory)
        path = directory / POSTERIOR_JSON
        document = json.loads(path.read_text())
        result = change(document, np.load(directory / POSTERIOR_NPZ)["chain"])
        if isinstance(result, np.ndarray):
            buffer = io.BytesIO()
            np.savez(buffer, chain=result)
            (directory / POSTERIOR_NPZ).write_bytes(buffer.getvalue())
            document["npz"]["sha256"] = sha256_bytes(buffer.getvalue())
        path.unlink()
        write_row(path, document, result)
        return directory

    def read(self, directory: Path):
        with StoreLock(self.store):
            region = region_module.read_region_directory(directory, self.spec, self.fit)
            return posterior_module.read_posterior(
                directory,
                region,
                self.spec,
                self.fit,
                reducer_identity=self.identity,
                error=Refused,
            )

    def test_known_good_and_each_check_refused(self):
        """The fixture posterior is read with its bytes, its draws' bytes, its searched columns
        and its summary; each check of the union, broken alone in a copy, is refused with the
        error class given, naming the file at fault and the field."""
        posterior = self.read(self.region)
        self.assertEqual(posterior.data, (self.region / POSTERIOR_JSON).read_bytes())
        self.assertEqual(posterior.draws, (self.region / POSTERIOR_NPZ).read_bytes())
        names = [parameter.name for parameter in self.spec.parameters.searched]
        self.assertEqual(posterior.summary.names, (*names, self.spec.inert_control.name))
        self.assertEqual(posterior.chain.shape, (50, 8, len(names)))

        def set_field(*keys, value):
            def change(document, chain):
                target = document
                for key in keys[:-1]:
                    target = target[key]
                target[keys[-1]] = value

            return change

        def no_npz(document, chain):
            del document["npz"]

        def swapped(document, chain):
            rows = document["summary"]["parameters"]
            rows[0], rows[1] = rows[1], rows[0]

        def missing(document, chain):
            document["summary"]["parameters"].pop()

        def extra(document, chain):
            rows = document["summary"]["parameters"]
            rows.append(dict(rows[-1], name="Extra"))

        def unmarked(document, chain):
            document["summary"]["parameters"][-1]["inert"] = False

        def interval(document):
            return document["summary"]["parameters"][0]["intervals"][1]

        def unit_text(document, chain):
            interval(document)["unit"][0] = "0.3"

        def unit_reversed(document, chain):
            interval(document)["unit"] = [0.8, 0.2]

        def no_unit(document, chain):
            del interval(document)["unit"]

        def physical_overflow(document, chain):
            interval(document)["physical"][0] = 10**400

        def not_finite(document, chain):
            chain[0, 0, 0] = np.nan
            return chain

        def one_step(document, chain):
            return chain[:1]

        def rows_of(document):
            return document["summary"]["parameters"]

        def relabelled(document, chain):
            interval(document)["level"] = 0.5

        def interval_missing(document, chain):
            rows_of(document)[0]["intervals"].pop(0)

        def summary_levels(document, chain):
            document["summary"]["levels"] = [0.68, 0.9]

        def other_scale(document, chain):
            rows_of(document)[0]["scale"] = "linear"

        def other_range(document, chain):
            rows_of(document)[0]["searched_range"] = [0.0, 1.0]

        def inert_range(document, chain):
            rows_of(document)[-1]["searched_range"] = [0.0, 1.0]

        def scale_reversed(document, chain):
            interval(document)["scale_coordinate"].reverse()

        def r_outside(document, chain):
            document["summary"]["correlation"]["r"][0][1] = 1.5

        def r_nan(document, chain):
            document["summary"]["correlation"]["r"][0][1] = math.nan

        def inert_flag(document, chain):
            rows_of(document)[-1]["inert"] = 1

        def correlation_row(document, chain):
            document["summary"]["correlation"]["r"].pop()

        def draws_altered(document, chain):
            document["npz"]["sha256"] = "0" * 64

        def narrow(document, chain):
            return chain[:, :, :-1]

        def outside(document, chain):
            chain[0, 0, 0] = 1.5
            return chain

        json_file, draws_file = POSTERIOR_JSON, POSTERIOR_NPZ
        width = len(names) + 1  # the searched parameters and the inert coordinate
        at = "summary.parameters[0].intervals[1]"
        rows = (
            (json_file, "format version 1", set_field("format_version", value=1)),
            (json_file, "npz.sha256: no such field", no_npz),
            (json_file, "spec.sha256", set_field("spec", "sha256", value="0" * 64)),
            (
                json_file,
                "fit_definition.identity",
                set_field("fit_definition", "identity", value="d"),
            ),
            (json_file, "reducer_set_identity", set_field("reducer_set_identity", value="f")),
            (json_file, "region.sha256", set_field("region", "sha256", value="0" * 64)),
            (json_file, "searched", set_field("searched", value=names[::-1])),
            (json_file, "inert.name 'NotInert'", set_field("inert", "name", value="NotInert")),
            (json_file, "inert.column 0", set_field("inert", "column", value=0)),
            (json_file, ("levels", "'0.68' is not a number"), set_field("levels", value=["0.68"])),
            (json_file, ("levels", "distinct"), set_field("levels", value=[0.68, 0.9, 0.9])),
            (json_file, ("levels", "too large"), set_field("levels", value=[0.68, 10**400])),
            (json_file, "summary.parameters rows", swapped),
            (json_file, "summary.parameters rows", missing),
            (json_file, "summary.parameters rows", extra),
            (json_file, "summary.parameters rows", unmarked),
            (json_file, (f"{at}: ", "'0.3' is not a number"), unit_text),
            (json_file, (f"{at}: ", "unit [0.8, 0.2]"), unit_reversed),
            (json_file, (f"{at}: ", "KeyError('unit')"), no_unit),
            (json_file, (f"{at}: ", "too large"), physical_overflow),
            (json_file, ("summary.correlation.r: ", "shape"), correlation_row),
            (draws_file, "SHA-256", draws_altered),
            (draws_file, f"chain of shape (50, 8, {width - 1})", narrow),
            (draws_file, f"chain of shape (50, 8, {width})", outside),
            (draws_file, f"chain of shape (50, 8, {width})", not_finite),
            (draws_file, f"chain of shape (1, 8, {width})", one_step),
            (json_file, "spec.sha256: no such field", set_field("spec", value=[])),
            (json_file, "summary.parameters[0].intervals levels", relabelled),
            (json_file, "summary.parameters[0].intervals levels", interval_missing),
            (json_file, "summary.levels", summary_levels),
            (json_file, "summary.parameters[0].scale 'linear'", other_scale),
            (json_file, "summary.parameters[0].searched_range (0.0, 1.0)", other_range),
            (json_file, f"summary.parameters[{len(names)}].searched_range", inert_range),
            (json_file, (f"{at}: ", "scale_coordinate"), scale_reversed),
            (json_file, ("summary.correlation.r: ", "[-1, 1]"), r_outside),
            (json_file, ("summary.correlation.r: ", "[-1, 1]"), r_nan),
            (json_file, "summary.parameters rows", inert_flag),
            (
                json_file,
                ("not a readable", "'utf-8' codec"),
                lambda d, c: json.dumps(d).encode("utf-16"),
            ),
            (
                json_file,
                ("not a readable", "BOM"),
                lambda d, c: codecs.BOM_UTF8 + json.dumps(d).encode(),
            ),
            (json_file, "not a readable posterior record", lambda d, c: UNREADABLE),
            (json_file, "not a readable posterior record", lambda d, c: b"{"),
        )
        for index, (file, fields, change) in enumerate(rows):
            fields = fields if isinstance(fields, tuple) else (fields,)
            with self.subTest(field=fields, index=index):
                directory = self.copy(index, change)
                with self.assertRaises(Refused) as caught:
                    self.read(directory)
                self.assertIn(f"{directory / file}: ", str(caught.exception))
                for field in fields:
                    self.assertIn(field, str(caught.exception))


if __name__ == "__main__":
    unittest.main()
