"""The swarms' agreement (:mod:`mimic_bench.agreement`), judged against its null control, and the
verdict the benchmark states from it (:func:`mimic_bench.benchmark.benchmark_verdict`).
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
from mimic_bench.agreement import agreement, start_batch_best, tightening  # noqa: E402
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


def swarms_of(scores, units, start_scores, start_units=None):
    """Stand-in swarms: each best point's score and unit coordinates, and a start batch of one
    point scoring ``start_scores`` at ``start_units`` (by default ``units``)."""
    return [
        SimpleNamespace(
            best=SimpleNamespace(score=s, unit=u),
            history=[SimpleNamespace(phase=SWARM, generation=1, score=s0, unit=u0)],
        )
        for s, u, s0, u0 in zip(scores, units, start_scores, start_units or units, strict=True)
    ]


class TestAgreement(unittest.TestCase):
    def test_known_good_agreement_with_the_values(self):
        """Scores 10, 11, 12.4 (spread 2.4) from start-batch bests 15, 20, 16 (spread 5): 2.4 <=
        0.5 x 5 = 2.5, agree. Parameter A (68% width 0.5 in log10) best at unit 0.3, 0.4, 0.45:
        scale 2u = 0.6, 0.8, 0.9, spread 0.3 <= 0.5, agree; B is not passed as constrained, so it
        is not judged."""
        result = agreement(
            swarms_of(
                [10.0, 11.0, 12.4], [(0.3, 0.0), (0.4, 1.0), (0.45, 0.5)], [15.0, 20.0, 16.0]
            ),
            summary_of({"A": 0.5, "B": 0.1}),
            ["A"],
        )
        self.assertAlmostEqual(result.spread, 2.4, places=12)
        self.assertEqual((result.lowest, result.null.spread, result.allowed), (10.0, 5.0, 2.5))
        self.assertTrue(result.scores_agree)
        [a] = result.parameters
        np.testing.assert_allclose(a.values, [0.6, 0.8, 0.9])
        self.assertAlmostEqual(a.spread, 0.3, places=12)
        self.assertEqual(a.width, 0.5)
        self.assertTrue(a.agree and result.agree)

    def test_known_bad_disagreement_both_ways(self):
        """Scores 10, 12.6 (2.6) from 15, 20 (allowing 2.5); parameter A at unit 0.1 and 0.45:
        spread 0.7 > 0.5. An infinite best score never agrees, and neither does any best when a
        start batch has no finite score (the allowance is undefined)."""
        summary = summary_of({"A": 0.5})
        result = agreement(swarms_of([10.0, 12.6], [(0.1,), (0.45,)], [15.0, 20.0]), summary, ["A"])
        self.assertFalse(result.scores_agree)
        self.assertAlmostEqual(result.parameters[0].spread, 0.7, places=12)
        self.assertFalse(result.parameters[0].agree)
        self.assertFalse(result.agree)
        for scores, starts in (([10.0, math.inf], [15.0, 20.0]), ([10.0, 10.0], [15.0, math.inf])):
            with self.subTest(scores=scores, starts=starts):
                result = agreement(swarms_of(scores, [(0.1,), (0.1,)], starts), summary, [])
                self.assertFalse(result.scores_agree)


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


class TestNullControl(unittest.TestCase):
    def test_the_start_batch_best_is_the_lowest_generation_one_point_the_earliest_on_a_tie(self):
        """Scores 3, 2, 2 at generation 1, 1 at generation 2 and 0.5 in a polish: the second
        point, not the later tie, the later generation or the polish. With every generation-1 point
        at +inf, the null best is +inf."""
        self.assertEqual(start_batch_best(swarm_run([3.0, 2.0, 2.0], 1.0)).key, "k1")
        self.assertEqual(start_batch_best(swarm_run([math.inf] * 2, 1.0)).score, math.inf)

    def test_the_relative_rule_judges_the_scores_against_the_start_batch_spread(self):
        """Bests 5.0, 5.1 and 5.2 (spread 0.2) at unit 0.5 from start-batch bests 6.84, 5.55 and
        6.05 (spread 1.29) at units 0.1, 0.5 and 0.9: a fraction of 0.5 allows 0.645 and agrees,
        0.1 allows 0.129 and differs. The null records the start-batch bests, not the searches'
        (A at scale 2u = 0.2, 1.0, 1.8, spread 1.6)."""
        swarms = [
            swarm_run([7.5, 6.84, 9.0], 5.0, start_unit=(0.1,)),
            swarm_run([5.55, 8.0], 5.1, start_unit=(0.5,)),
            swarm_run([6.05, 6.5], 5.2, start_unit=(0.9,)),
        ]
        summary = summary_of({"A": 0.5})
        for fraction, allowed, agrees in ((0.5, 0.645, True), (0.1, 0.129, False)):
            with self.subTest(fraction=fraction):
                result = agreement(swarms, summary, ["A"], score_null_fraction=fraction)
                self.assertAlmostEqual(result.allowed, allowed, places=12)
                self.assertEqual(result.scores_agree, agrees)
                self.assertEqual(result.as_json()["score_null_fraction"], fraction)
        null = agreement(swarms, summary, ["A"]).null
        self.assertEqual(null.scores, (6.84, 5.55, 6.05))
        self.assertAlmostEqual(null.spread, 1.29, places=12)
        [(name, values, spread)] = null.parameters
        np.testing.assert_allclose(values, [0.2, 1.0, 1.8])
        self.assertEqual(name, "A")
        self.assertAlmostEqual(spread, 1.6, places=12)

    def test_tightening_is_each_searched_spread_over_the_nulls(self):
        """Searches scoring 5.0, 5.1 and 5.2 at unit 0.5 against start-batch bests scoring 6.84,
        5.55 and 6.05 at units 0.1, 0.5 and 0.9 (scale 2u, a spread of 1.6): scores 0.2 / 1.29,
        A 0 / 1.6. Start-batch bests at one point give A's null spread 0, and a search scored
        +inf leaves the scores' ratio undefined: None."""
        summary = summary_of({"A": 0.5})
        starts = [6.84, 5.55, 6.05]
        spread_out = [(0.1,), (0.5,), (0.9,)]
        searched = agreement(
            swarms_of([5.0, 5.1, 5.2], [(0.5,)] * 3, starts, spread_out), summary, ["A"]
        )
        tight = tightening(searched)
        self.assertAlmostEqual(tight["scores"], 0.2 / 1.29, places=12)
        self.assertEqual(tight["parameters"], {"A": 0.0})
        same = agreement(
            swarms_of([5.0, 5.1, 5.2], spread_out, starts, [(0.5,)] * 3), summary, ["A"]
        )
        self.assertEqual(tightening(same)["parameters"], {"A": None})
        failed = agreement(swarms_of([5.0, math.inf], [(0.5,)] * 2, starts[:2]), summary, ["A"])
        self.assertIsNone(tightening(failed)["scores"])


class TestVerdict(unittest.TestCase):
    SUMMARY = summary_of({"A": 0.5})

    def verdict(self, scores, constrained=("A",), units=((0.3,), (0.4,)), label=CONSISTENT):
        """The verdict of searches scoring ``scores`` at ``units`` from start batches scoring 10
        and 20 (so the scores agree within a spread of 5)."""
        agreed = agreement(swarms_of(scores, units, [10.0, 20.0]), self.SUMMARY, constrained)
        return benchmark_verdict(agreed, list(constrained), label)

    def test_known_bad_a_vacuous_pass_is_only_one_with_no_parameter_constrained(self):
        """Agreeing searches with a constrained parameter are not vacuous; with none, only the
        scores are judged and the verdict says so; a gate that does not agree is never vacuous."""
        judged = self.verdict([10.0, 11.0])
        self.assertEqual((judged["searches"], judged["differ"]), ("agree", []))
        self.assertFalse(judged["vacuous"])
        self.assertIsNone(judged["vacuous_reason"])
        vacuous = self.verdict([10.0, 11.0], constrained=())
        self.assertEqual(vacuous["searches"], "agree")
        self.assertTrue(vacuous["vacuous"])
        self.assertEqual(vacuous["vacuous_reason"], "no parameter constrained")
        self.assertIn("only the scores are judged", verdict_line(vacuous))
        for constrained in (("A",), ()):
            verdict = self.verdict([10.0, 20.0], constrained=constrained)
            self.assertEqual(verdict["searches"], "disagree")
            self.assertFalse(verdict["vacuous"])
            self.assertIsNone(verdict["vacuous_reason"])

    def test_the_verdict_names_what_differs_and_the_line_states_it(self):
        """Scores differ; parameter A differs (units 0.1 and 0.45 spread 0.7 > 0.5); a best
        outside the region keeps its label; no run with a score has no label."""
        both = self.verdict([10.0, 20.0], units=((0.1,), (0.45,)), label=OUTSIDE)
        self.assertEqual((both["searches"], both["differ"]), ("disagree", ["scores", "A"]))
        self.assertEqual(both["best"], OUTSIDE)
        only_parameter = self.verdict([10.0, 11.0], units=((0.1,), (0.45,)))
        self.assertEqual(only_parameter["differ"], ["A"])
        for verdict in (both, self.verdict([10.0, 11.0], label=None)):
            line = verdict_line(verdict)
            self.assertTrue(line.startswith("benchmark verdict:"), line)
            self.assertIn(verdict["searches"], line)
            for name in verdict["differ"]:
                self.assertIn(name, line)
            self.assertIn(verdict["best"] or "no run has a score", line)
