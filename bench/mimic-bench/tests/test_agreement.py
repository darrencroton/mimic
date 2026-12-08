"""The swarms' agreement (:mod:`mimic_bench.agreement`), its null control and the verdict the
benchmark states from them (:func:`mimic_bench.benchmark.benchmark_verdict`).
"""

import math
import os
import sys
import unittest
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fixtures import SUBSTEPS  # noqa: E402
from mimic_bench.agreement import (  # noqa: E402
    agreement,
    null_agreement,
    start_batch_best,
    tightening,
)
from mimic_bench.benchmark import benchmark_verdict, verdict_line  # noqa: E402
from mimic_bench.benchmark_base import CONSISTENT, OUTSIDE  # noqa: E402
from mimic_bench.posterior import Interval, ParameterSummary, Summary  # noqa: E402
from mimic_bench.search import POLISH, SWARM  # noqa: E402
from mimic_bench.searches import SwarmPoint, SwarmRun  # noqa: E402


def summary_of(widths: dict) -> Summary:
    """A posterior summary with, per parameter, a ``log`` scale on [1, 100] (scale coordinates
    0 to 2) and its 68% interval of the given width in the scale coordinate, starting at 0.5."""
    parameters = tuple(
        ParameterSummary(
            name,
            "log",
            (1.0, 100.0),
            (
                Interval(
                    0.68,
                    (0.25, 0.25 + width / 2.0),
                    (0.5, 0.5 + width),
                    (10**0.5, 10 ** (0.5 + width)),
                ),
            ),
            (0.5, 1.0, 10.0),
            (0.5, 1.0, 10.0),
            None,
        )
        for name, width in widths.items()
    )
    return Summary((0.68,), parameters, np.eye(len(widths)), 0.5, (), (), np.zeros(0), 0)


def swarms_of(scores, units):
    """Stand-in swarms: only each best point's score and unit coordinates are read."""
    return [
        SimpleNamespace(best=SimpleNamespace(score=s, unit=u))
        for s, u in zip(scores, units, strict=True)
    ]


class TestAgreement(unittest.TestCase):
    def test_known_good_agreement_with_the_values(self):
        """Scores 10, 11, 12.4: spread 2.4 against 2 + 0.05 x 10 = 2.5, agree. Parameter A (68%
        width 0.5 in log10) best at unit 0.3, 0.4, 0.45: scale 2u = 0.6, 0.8, 0.9, spread 0.3 <=
        0.5, agree; B is not passed as constrained, so it is not judged."""
        result = agreement(
            swarms_of([10.0, 11.0, 12.4], [(0.3, 0.0), (0.4, 1.0), (0.45, 0.5)]),
            summary_of({"A": 0.5, "B": 0.1}),
            ["A"],
            score_margin=2.0,
            score_fraction=0.05,
        )
        self.assertAlmostEqual(result.spread, 2.4, places=12)
        self.assertEqual((result.lowest, result.allowed), (10.0, 2.5))
        self.assertTrue(result.scores_agree)
        [a] = result.parameters
        np.testing.assert_allclose(a.values, [0.6, 0.8, 0.9])
        self.assertAlmostEqual(a.spread, 0.3, places=12)
        self.assertEqual(a.width, 0.5)
        self.assertTrue(a.agree and result.agree)

    def test_known_bad_disagreement_both_ways_and_thresholds_passed_in(self):
        """Scores 10, 12.6: spread 2.6 > 2.5; parameter A at unit 0.1 and 0.45: spread 0.7 > 0.5.
        A margin of 3 passes the scores; an infinite best score never agrees."""
        swarms = swarms_of([10.0, 12.6], [(0.1,), (0.45,)])
        summary = summary_of({"A": 0.5})
        result = agreement(swarms, summary, ["A"], score_margin=2.0, score_fraction=0.05)
        self.assertFalse(result.scores_agree)
        self.assertAlmostEqual(result.parameters[0].spread, 0.7, places=12)
        self.assertFalse(result.parameters[0].agree)
        self.assertFalse(result.agree)
        wider = agreement(swarms, summary, ["A"], score_margin=3.0, score_fraction=0.05)
        self.assertTrue(wider.scores_agree)
        infinite = agreement(
            swarms_of([10.0, math.inf], [(0.1,), (0.1,)]), summary, [], score_margin=100.0
        )
        self.assertFalse(infinite.scores_agree)
        self.assertEqual(infinite.spread, math.inf)


def swarm_run(start_scores, best_score, unit=(0.5,), start_unit=None):
    """A real :class:`SwarmRun` of a start batch scoring ``start_scores`` (generation 1, at
    ``start_unit``, by default ``unit``), a second generation point scoring ``best_score`` (its
    best, at ``unit``) and a polish point scoring far lower, which is no part of the start batch."""

    def point(generation, score, key, phase=SWARM, at=unit):
        return SwarmPoint(
            generation, "set", key, at, at, SUBSTEPS, key, score, None, "verified", phase=phase
        )

    start = tuple(
        point(1, score, f"k{i}", at=start_unit or unit) for i, score in enumerate(start_scores)
    )
    history = (*start, point(2, best_score, "best"), point(None, 0.5, "polish", phase=POLISH))
    return SwarmRun(
        1,
        len(start),
        2,
        ((0.0, 1.0),) * len(unit),
        SUBSTEPS,
        "h",
        "p",
        (),
        (),
        (),
        ("A",),
        history,
        history[-2],
        (),
        0,
        (),
        "swarm",
    )


class TestNullAgreement(unittest.TestCase):
    def test_the_start_batch_best_is_the_lowest_generation_one_point_the_earliest_on_a_tie(self):
        """Scores 3, 2, 2 at generation 1, 1 at generation 2 and 0.5 in a polish: the second
        point, not the later tie, the later generation or the polish. With every generation-1 point
        at +inf, the null best is +inf."""
        self.assertEqual(start_batch_best(swarm_run([3.0, 2.0, 2.0], 1.0)).key, "k1")
        self.assertEqual(start_batch_best(swarm_run([math.inf] * 2, 1.0)).score, math.inf)

    def test_known_good_the_null_is_the_agreement_of_the_start_batch_bests(self):
        """Start-batch bests 6.84, 5.55 and 6.05 spread 1.29 against 2 + 0.05 x 5.55 = 2.2775: the
        null's scores agree. It is :func:`agreement` of those bests, not of the searches' (5.0,
        5.1, 5.2, which spread 0.2 against 2.25), and of their coordinates: the start-batch bests
        sit at units 0.1, 0.5 and 0.9, so the null's parameter A differs, while the searches' bests
        all sit at 0.5 and agree. The thresholds are the ones passed (1 and 0 allow 1: differ)."""
        swarms = [
            swarm_run([7.5, 6.84, 9.0], 5.0, start_unit=(0.1,)),
            swarm_run([5.55, 8.0], 5.1, start_unit=(0.5,)),
            swarm_run([6.05, 6.5], 5.2, start_unit=(0.9,)),
        ]
        summary = summary_of({"A": 0.5})
        thresholds = {"score_margin": 2.0, "score_fraction": 0.05}
        null = null_agreement(swarms, summary, ["A"], **thresholds)
        self.assertEqual(null.scores, (6.84, 5.55, 6.05))
        self.assertAlmostEqual(null.spread, 1.29, places=12)
        self.assertAlmostEqual(null.allowed, 2.2775, places=12)
        self.assertTrue(null.scores_agree)
        self.assertEqual(
            null.as_json(),
            agreement(
                swarms_of([6.84, 5.55, 6.05], [(0.1,), (0.5,), (0.9,)]),
                summary,
                ["A"],
                **thresholds,
            ).as_json(),
        )
        self.assertFalse(null.parameters[0].agree or null.agree)
        searched = agreement(swarms, summary, ["A"], **thresholds)
        self.assertEqual(searched.scores, (5.0, 5.1, 5.2))
        self.assertTrue(searched.parameters[0].agree)
        strict = null_agreement(swarms, summary, ["A"], score_margin=1.0, score_fraction=0.0)
        self.assertEqual(
            (strict.score_margin, strict.score_fraction, strict.allowed), (1.0, 0.0, 1.0)
        )
        self.assertFalse(strict.scores_agree)

    def test_tightening_is_each_searched_spread_over_the_nulls(self):
        """Searches scoring 5.0, 5.1 and 5.2 at unit 0.5 against start-batch bests scoring 6.84,
        5.55 and 6.05 at units 0.1, 0.5 and 0.9 (scale 2u, a spread of 1.6): scores 0.2 / 1.29,
        A 0 / 1.6. Roles swapped, A's null spread is 0, and a search scored +inf leaves the
        scores' ratio undefined: None."""
        summary = summary_of({"A": 0.5})
        searched = agreement(swarms_of([5.0, 5.1, 5.2], [(0.5,)] * 3), summary, ["A"])
        null = agreement(swarms_of([6.84, 5.55, 6.05], [(0.1,), (0.5,), (0.9,)]), summary, ["A"])
        tight = tightening(searched, null)
        self.assertAlmostEqual(tight["scores"], 0.2 / 1.29, places=12)
        self.assertEqual(tight["parameters"], {"A": 0.0})
        self.assertEqual(tightening(null, searched)["parameters"], {"A": None})
        failed = agreement(swarms_of([5.0, math.inf], [(0.5,)] * 2), summary, ["A"])
        self.assertIsNone(tightening(failed, null)["scores"])

    def test_the_relative_rule_judges_the_scores_against_the_start_batch_spread(self):
        """Bests 5.0, 5.1 and 5.2 (spread 0.2) from start-batch bests 6.84, 5.55 and 6.05 (spread
        1.29): a fraction of 0.5 allows 0.645 and agrees, 0.1 allows 0.129 and differs. The null,
        judged against its own spread, differs. The fraction is recorded only when given."""
        swarms = [
            swarm_run([7.5, 6.84, 9.0], 5.0),
            swarm_run([5.55, 8.0], 5.1),
            swarm_run([6.05, 6.5], 5.2),
        ]
        summary = summary_of({"A": 0.5})
        for fraction, allowed, agrees in ((0.5, 0.645, True), (0.1, 0.129, False)):
            with self.subTest(fraction=fraction):
                result = agreement(swarms, summary, ["A"], score_null_fraction=fraction)
                self.assertAlmostEqual(result.allowed, allowed, places=12)
                self.assertEqual(result.scores_agree, agrees)
                self.assertEqual(result.as_json()["score_null_fraction"], fraction)
        null = null_agreement(swarms, summary, ["A"], score_null_fraction=0.5)
        self.assertFalse(null.scores_agree)
        self.assertNotIn("score_null_fraction", agreement(swarms, summary, ["A"]).as_json())

    def test_known_bad_a_start_batch_of_infinite_scores_never_agrees(self):
        null = null_agreement(
            [swarm_run([math.inf, math.inf], 1.0)] * 2, summary_of({"A": 0.5}), ["A"]
        )
        self.assertEqual(null.scores, (math.inf, math.inf))
        self.assertFalse(null.scores_agree)


class TestVerdict(unittest.TestCase):
    SUMMARY = summary_of({"A": 0.5})

    def verdict(
        self, scores, null_scores, constrained=("A",), units=((0.3,), (0.4,)), label=CONSISTENT
    ):
        """The verdict of searches scoring ``scores`` at ``units`` whose start batches scored
        ``null_scores`` (the null's parameter values are the searches')."""
        agreed = agreement(swarms_of(scores, units), self.SUMMARY, constrained)
        null = agreement(swarms_of(null_scores, units), self.SUMMARY, constrained)
        return benchmark_verdict(agreed, null, list(constrained), label)

    def test_known_good_an_agreement_the_null_does_not_share_is_not_vacuous(self):
        """Three searches whose bests (5.0, 5.1, 5.2) agree and whose start-batch bests (6, 12, 8)
        spread 6 against 2 + 0.05 x 6 = 2.3: the null's scores differ."""
        swarms = [swarm_run([6.0, 9.0], 5.0), swarm_run([12.0, 13.0], 5.1), swarm_run([8.0], 5.2)]
        agreed = agreement(swarms, self.SUMMARY, ["A"])
        null = null_agreement(swarms, self.SUMMARY, ["A"])
        self.assertTrue(agreed.agree)
        self.assertFalse(null.scores_agree)
        verdict = benchmark_verdict(agreed, null, ["A"], CONSISTENT)
        self.assertEqual(verdict["searches"], "agree")
        self.assertEqual(verdict["differ"], [])
        self.assertFalse(verdict["vacuous"])
        self.assertIsNone(verdict["vacuous_reason"])

    def test_known_bad_a_vacuous_pass_is_flagged_with_its_reason(self):
        """Start batches that already agree; no constrained parameter (also when the null agrees,
        and then that reason wins); a gate that does not agree is never vacuous."""
        cases = {
            "null control agrees": self.verdict([10.0, 11.0], [10.0, 11.5]),
            "no parameter constrained": self.verdict([10.0, 11.0], [10.0, 11.5], constrained=()),
        }
        for reason, verdict in cases.items():
            with self.subTest(reason):
                self.assertEqual(verdict["searches"], "agree")
                self.assertTrue(verdict["vacuous"])
                self.assertEqual(verdict["vacuous_reason"], reason)
        self.assertEqual(
            self.verdict([10.0, 11.0], [10.0, 20.0], constrained=())["vacuous_reason"],
            "no parameter constrained",
        )
        for null_scores in ([10.0, 11.0], [10.0, 20.0]):
            verdict = self.verdict([10.0, 20.0], null_scores)
            self.assertEqual(verdict["searches"], "disagree")
            self.assertFalse(verdict["vacuous"])
            self.assertIsNone(verdict["vacuous_reason"])

    def test_the_verdict_names_what_differs_and_the_line_states_it(self):
        """Scores differ; parameter A differs (units 0.1 and 0.45 spread 0.7 > 0.5); a best
        outside the region keeps its label; no run with a score has no label."""
        both = self.verdict([10.0, 20.0], [10.0, 20.0], units=((0.1,), (0.45,)), label=OUTSIDE)
        self.assertEqual((both["searches"], both["differ"]), ("disagree", ["scores", "A"]))
        self.assertEqual(both["best"], OUTSIDE)
        only_parameter = self.verdict([10.0, 11.0], [10.0, 20.0], units=((0.1,), (0.45,)))
        self.assertEqual(only_parameter["differ"], ["A"])
        for verdict in (both, self.verdict([10.0, 11.0], [10.0, 20.0], label=None)):
            line = verdict_line(verdict)
            self.assertTrue(line.startswith("benchmark verdict:"), line)
            self.assertIn(verdict["searches"], line)
            for name in verdict["differ"]:
                self.assertIn(name, line)
            self.assertIn(verdict["best"] or "no run has a score", line)
        vacuous = verdict_line(self.verdict([10.0, 11.0], [10.0, 11.5]))
        self.assertIn("null control agrees", vacuous)
