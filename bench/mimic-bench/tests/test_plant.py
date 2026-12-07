"""``plant points`` (:mod:`mimic_bench.plant`): the parameter vectors truths will be planted at.

* A known-good control reproduces, under design mapping 1, the three points a stored points file
  holds for the shipped ``sage16`` spec, the example rule and one seed.
* The selection function is checked on hand-built candidates: each rule rejects a candidate for its
  own reason and accepts a neighbour just on the other side of its threshold.
* The rule file is strict, the output is one set of bytes per seed, and the command refuses what it
  cannot plant with nothing written.
"""

import contextlib
import hashlib
import io
import json
import os
import sys
import unittest
from unittest import mock

import numpy as np
import scipy
import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.cli as cli  # noqa: E402
import mimic_bench.plant as plant  # noqa: E402
from common import BENCH_DIR, MINI_STORE_SPEC, REPO_ROOT, tmp_path  # noqa: E402
from mimic_bench import design  # noqa: E402
from mimic_bench.calibration_spec import load_calibration_spec  # noqa: E402
from mimic_bench.plant import (  # noqa: E402
    PlantError,
    PlantRule,
    load_rule,
    parse_rule,
    select_points,
)

SAGE16_SPEC = BENCH_DIR / "specs" / "sage16-calibration.yaml"
EXAMPLE_RULE = BENCH_DIR / "specs" / "sage16-plant-rule.yaml"
SEED = 1327570842907815265938988023227171616451694205381
"""The integer value of the 40-hex commit ``e88a55e162e472b108141ccd344e499b02e499c5``."""

CONTROL = {
    "P1": {
        "candidate_index": 56,
        "numerics": 10,
        "inert": 0.35242567025125027,
        "unit": [
            0.784099985845387,
            0.6582049233838916,
            0.5894676288589835,
            0.8911012504249811,
            0.95,
            0.6715469062328339,
            0.5985954171046615,
            0.20192862302064896,
            0.5525369578972459,
            0.1962236063554883,
            0.7514667343348265,
            0.6230352576822042,
            0.6724003190174699,
        ],
        "physical": [
            0.12477418476718162,
            3.8227695060152334,
            3.1505874277425194,
            1.0564704159512848,
            0.6385049418905885,
            0.13896398849338867,
            0.02060258607758552,
            0.0019155085773054903,
            0.42101478315889834,
            0.017848944254219533,
            0.45088004060089587,
            0.3492141030728817,
            1.6128377098393358,
        ],
    },
    "P2": {
        "candidate_index": 118,
        "numerics": 10,
        "inert": 0.7963520837947726,
        "unit": [
            0.16339695639908314,
            0.7122901529073715,
            0.4749906463548541,
            0.8901733998209238,
            0.6924981297925115,
            0.1434050602838397,
            0.2599690752103925,
            0.7661998309195042,
            0.8267245218157768,
            0.10773677192628384,
            0.685584963299334,
            0.27206203807145357,
            0.3313282513990998,
        ],
        "physical": [
            0.01692073183333865,
            4.451046005028368,
            2.2830634306159365,
            1.053319830669895,
            0.27873537928904185,
            0.025385846744805252,
            0.006926955951594468,
            0.0117788095090581,
            0.5306898087263108,
            0.014309470877051353,
            0.4113509779796004,
            0.20882481522858143,
            0.6264681224327807,
        ],
    },
    "P3": {
        "candidate_index": 146,
        "numerics": 30,
        "inert": 0.9793022107332945,
        "unit": [
            0.26420447416603565,
            0.6604789001867175,
            0.8011424513533711,
            0.3010059576481581,
            0.7108718669041991,
            0.21163786947727203,
            0.7058929782360792,
            0.6394994361326098,
            0.1825265772640705,
            0.4209890943020582,
            0.35076701641082764,
            0.34195458982139826,
            0.7038289066404104,
        ],
        "physical": [
            0.023406797876309646,
            3.8473045730565207,
            5.71513051652389,
            0.1581027854653774,
            0.2957178081108148,
            0.03162110394130974,
            0.029101628396558433,
            0.007833968975388232,
            0.2730106309056282,
            0.026839563772082332,
            0.21046020984649658,
            0.2367818359285593,
            1.7596830855670151,
        ],
    },
}
"""Copied from the stored points file (SHA-256 ``cda2d4bc...``; 144 of 147 candidates rejected), the
values under mapping 1 in the venv's scipy 1.18.1 and numpy 2.3.4: the 13 searched parameters'
unit and physical values in spec order."""


def run(arguments):
    """``cli.main(arguments)``'s exit status and standard error."""
    err = io.StringIO()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
        return cli.main(arguments), err.getvalue()


def points_arguments(out, seed=7, *extra, rule=None, spec=MINI_STORE_SPEC):
    return [
        "plant",
        "points",
        "--spec",
        str(spec),
        "--rule",
        str(rule),
        "--seed",
        str(seed),
        "--out",
        str(out),
        *extra,
    ]


class TestControl(unittest.TestCase):
    """The shipped spec, the example rule and the commit-derived seed give the stored points."""

    def test_known_good_the_stored_points_are_reproduced_under_mapping_1(self):
        out = tmp_path(self) / "points.json"
        status, err = run(
            points_arguments(out, SEED, "--mapping", "1", rule=EXAMPLE_RULE, spec=SAGE16_SPEC)
        )
        self.assertEqual(status, 0, err)
        document = json.loads(out.read_text())
        self.assertEqual(document["mapping"], 1)
        self.assertEqual(sum(sum(r.values()) for r in document["rejections"].values()), 144)
        self.assertEqual([p["label"] for p in document["points"]], list(CONTROL))
        for point in document["points"]:
            want = CONTROL[point["label"]]
            self.assertEqual(point["candidate_index"], want["candidate_index"])
            self.assertEqual(point["numerics"], want["numerics"])
            self.assertEqual(point["inert"]["unit"], want["inert"])
            self.assertEqual(list(point["unit"].values()), want["unit"])
            self.assertEqual(list(point["physical"].values()), want["physical"])
        self.assertEqual(document["points"][0]["unit"]["ReIncorporationFactor"], 0.95)

    def test_the_example_rule_loads_through_the_reader(self):
        spec = load_calibration_spec(SAGE16_SPEC, REPO_ROOT)
        rule, _ = load_rule(EXAMPLE_RULE, spec)
        self.assertEqual(
            (rule.count, rule.numerics, rule.fixed),
            (3, (10, 10, 30), ("ReIncorporationFactor", 0.95)),
        )


NAMES = ["a", "b", "c"]
SHIPPED = [0.5, 0.5, 0.5]


def hand_rule(**changes):
    values = dict(
        identifiable=("a",),
        count=1,
        domain=(0.1, 0.9),
        shipped=0.3,
        identifiable_distance=0.2,
        pair=0.4,
        numerics=(10,),
        candidates_log2=1,
        fixed=None,
    )
    return PlantRule(**{**values, **changes})


class TestSelection(unittest.TestCase):
    """Each rule rejects a hand-built candidate for its reason; its neighbour is accepted."""

    CASES = (
        # name, rule changes, rejected candidate, accepted neighbour just inside the threshold
        ("domain", {}, [0.91, 0.5, 0.5, 0.5], [0.9, 0.5, 0.5, 0.99]),  # inert outside: fine
        ("shipped", {"shipped": 0.25}, [0.74, 0.5, 0.5, 0.5], [0.76, 0.5, 0.5, 0.5]),
        ("identifiable", {}, [0.6, 0.9, 0.5, 0.5], [0.72, 0.9, 0.5, 0.5]),
    )

    def test_each_rule_rejects_for_its_reason_and_accepts_the_neighbour(self):
        for reason, changes, bad, good in self.CASES:
            with self.subTest(reason):
                chosen = select_points(np.array([bad, good]), NAMES, SHIPPED, hand_rule(**changes))
                self.assertEqual([c.index for c in chosen], [1])
                self.assertEqual(
                    chosen[0].rejections, {**dict.fromkeys(plant.REASONS, 0), reason: 1}
                )

    def test_a_candidate_too_close_to_an_accepted_point_is_rejected_for_pair(self):
        rows = np.array([[0.9, 0.5, 0.9, 0.1], [0.9, 0.5, 0.7, 0.1], [0.9, 0.5, 0.49, 0.1]])
        chosen = select_points(rows, NAMES, SHIPPED, hand_rule(count=2, numerics=(10, 10)))
        self.assertEqual([c.index for c in chosen], [0, 2])
        self.assertEqual(chosen[1].rejections["pair"], 1)
        self.assertAlmostEqual(chosen[1].distances["pair"]["P1"], 0.41)

    def test_the_fixed_coordinate_is_exempt_for_the_first_point_only(self):
        rows = np.array(
            [
                [0.5, 0.95, 0.9, 0.1],  # another coordinate outside the domain: rejected
                [0.5, 0.5, 0.9, 0.1],
                [0.95, 0.2, 0.2, 0.1],
                [0.8, 0.2, 0.2, 0.1],
            ]
        )
        rule = hand_rule(count=2, numerics=(10, 10), pair=0.2, fixed=("a", 0.95))
        first, second = select_points(rows, NAMES, SHIPPED, rule)
        self.assertEqual((first.index, first.unit[0]), (1, 0.95))
        self.assertEqual(first.rejections["domain"], 1)
        self.assertEqual((second.index, second.rejections["domain"]), (3, 1))

    def test_candidates_that_run_out_name_the_points_found(self):
        rows = np.array([[0.9, 0.5, 0.9, 0.1], [0.9, 0.5, 0.7, 0.1]])
        with self.assertRaisesRegex(PlantError, "found 1 of 2"):
            select_points(rows, NAMES, SHIPPED, hand_rule(count=2, numerics=(10, 10)))


def valid_rule(spec):
    names = [p.name for p in spec.parameters.searched]
    return {
        "identifiable": names[:2],
        "points": {
            "count": 2,
            "domain": [0.1, 0.9],
            "min_distance": {"shipped": 0.3, "identifiable": 0.1, "pair": 0.4},
            "numerics": [10, 20],
            "candidates_log2": 10,
        },
    }


class TestRule(unittest.TestCase):
    """The rule file is strict, and each refusal names the key at fault."""

    @classmethod
    def setUpClass(cls):
        cls.spec = load_calibration_spec(MINI_STORE_SPEC, REPO_ROOT)

    REFUSALS = (
        ("an unknown key", lambda r: r.update(extra=1), "extra"),
        ("a missing identifiable", lambda r: r.pop("identifiable"), "identifiable"),
        ("a missing points key", lambda r: r["points"].pop("count"), "points.count"),
        ("an unknown points key", lambda r: r["points"].update(extra=1), "points.extra"),
        (
            "numerics of the wrong length",
            lambda r: r["points"].update(numerics=[10]),
            "points.numerics",
        ),
        (
            "numerics below the range",
            lambda r: r["points"].update(numerics=[9, 20]),
            "points.numerics",
        ),
        (
            "numerics above the range",
            lambda r: r["points"].update(numerics=[10, 21]),
            "points.numerics",
        ),
        (
            "a domain with low >= high",
            lambda r: r["points"].update(domain=[0.5, 0.5]),
            "points.domain",
        ),
        ("a domain above 1", lambda r: r["points"].update(domain=[0.5, 1.5]), "points.domain"),
        ("a name that is not searched", lambda r: r.update(identifiable=["Nope"]), "identifiable"),
        ("a count of 0", lambda r: r["points"].update(count=0), "points.count"),
        (
            "candidates_log2 of 25",
            lambda r: r["points"].update(candidates_log2=25),
            "points.candidates_log2",
        ),
        (
            "a negative distance",
            lambda r: r["points"]["min_distance"].update(pair=-1),
            "points.min_distance",
        ),
        (
            "a missing distance",
            lambda r: r["points"]["min_distance"].pop("pair"),
            "points.min_distance.pair",
        ),
        (
            "an unknown fixed parameter",
            lambda r: r["points"].update(fixed={"parameter": "Nope", "unit": 0.5}),
            "points.fixed.parameter",
        ),
        (
            "a fixed unit above 1",
            lambda r: r["points"].update(fixed={"parameter": "Yield", "unit": 2}),
            "points.fixed.unit",
        ),
    )

    def test_each_refusal_is_a_plant_error_naming_the_key(self):
        for label, change, key in self.REFUSALS:
            with self.subTest(label):
                raw = valid_rule(self.spec)
                change(raw)
                with self.assertRaises(PlantError) as caught:
                    parse_rule(raw, self.spec)
                self.assertIn(key, str(caught.exception))

    def test_a_valid_rule_with_gates_is_read_and_gates_are_ignored(self):
        raw = valid_rule(self.spec)
        raw["gates"] = {"anything": 1}
        self.assertEqual(parse_rule(raw, self.spec).count, 2)

    def test_a_spec_with_no_substeps_range_refuses_numerics(self):
        raw = yaml.safe_load(MINI_STORE_SPEC.read_text())
        raw["substeps"] = {"fixed": 10}
        path = tmp_path(self) / "spec.yaml"
        path.write_text(yaml.safe_dump(raw, sort_keys=False))
        with self.assertRaisesRegex(PlantError, "points.numerics"):
            parse_rule(valid_rule(self.spec), load_calibration_spec(path, REPO_ROOT))

    def test_an_unreadable_file_and_a_top_level_that_is_not_a_mapping_name_the_file(self):
        base = tmp_path(self)
        listed = base / "list.yaml"
        listed.write_text("- a\n")
        for path in (base / "missing.yaml", listed):
            with self.subTest(path.name):
                with self.assertRaises(PlantError) as caught:
                    load_rule(path, self.spec)
                self.assertIn(str(path), str(caught.exception))


class TestCommand(unittest.TestCase):
    """The command's bytes, refusals and exit statuses."""

    def setUp(self):
        self.base = tmp_path(self)
        self.spec = load_calibration_spec(MINI_STORE_SPEC, REPO_ROOT)
        self.rule = self.base / "rule.yaml"
        self.rule.write_text(yaml.safe_dump(valid_rule(self.spec)))

    def points(self, name, seed=7, *extra):
        out = self.base / name
        status, err = run(points_arguments(out, seed, *extra, rule=self.rule))
        return status, err, out

    def test_one_seed_gives_identical_bytes_and_another_seed_other_points(self):
        _, _, first = self.points("a.json")
        _, _, again = self.points("b.json")
        _, _, other = self.points("c.json", 8)
        self.assertEqual(first.read_bytes(), again.read_bytes())
        self.assertNotEqual(
            json.loads(first.read_text())["points"], json.loads(other.read_text())["points"]
        )

    def test_the_file_records_its_sources_and_the_mapping_used(self):
        status, err, out = self.points("a.json")
        self.assertEqual(status, 0, err)
        document = json.loads(out.read_text())
        spec_bytes, rule_bytes = MINI_STORE_SPEC.read_bytes(), self.rule.read_bytes()
        self.assertEqual(document["spec"]["sha256"], hashlib.sha256(spec_bytes).hexdigest())
        self.assertEqual(document["rule"]["sha256"], hashlib.sha256(rule_bytes).hexdigest())
        self.assertEqual(document["seed"], 7)
        self.assertEqual(document["mapping"], design.MAPPING_VERSION)
        self.assertEqual(
            document["libraries"], {"numpy": np.__version__, "scipy": scipy.__version__}
        )
        self.assertEqual(document["sobol"], {"dimension": 14, "candidates": 1024})
        names = [p.name for p in self.spec.parameters.searched]
        for point in document["points"]:
            self.assertEqual(list(point["physical"]), names)

    def test_the_mappings_give_the_same_candidates_and_differ_where_they_map(self):
        documents = []
        for mapping in ("1", "2"):
            _, _, out = self.points(f"m{mapping}.json", 7, "--mapping", mapping)
            documents.append(json.loads(out.read_text()))
        one, two = documents
        self.assertEqual((one["mapping"], two["mapping"]), (1, 2))
        for left, right in zip(one["points"], two["points"], strict=True):
            self.assertEqual(left["candidate_index"], right["candidate_index"])
            self.assertEqual(left["unit"], right["unit"])
            self.assertNotEqual(left["u_numerics_drawn"], right["u_numerics_drawn"])
            self.assertEqual(left["physical"]["Yield"], right["physical"]["Yield"])  # linear
        log_scaled = [p.name for p in self.spec.parameters.searched if p.scale == "log"]
        self.assertTrue(
            any(
                left["physical"][name] != right["physical"][name]
                for left, right in zip(one["points"], two["points"], strict=True)
                for name in log_scaled
            )
        )

    def test_a_mapping_outside_the_known_ones_is_refused_naming_the_option(self):
        status, err, out = self.points("a.json", 7, "--mapping", "3")
        self.assertEqual(status, 1)
        self.assertIn("--mapping", err)
        self.assertFalse(out.exists())

    def test_an_existing_out_is_refused_and_left_alone(self):
        out = self.base / "a.json"
        out.write_text("kept")
        status, err, _ = self.points("a.json")
        self.assertEqual((status, out.read_text()), (1, "kept"))
        self.assertIn("--out", err)

    def test_a_rule_that_cannot_be_met_is_refused_with_nothing_written(self):
        raw = valid_rule(self.spec)
        raw["points"]["min_distance"]["pair"] = 100
        self.rule.write_text(yaml.safe_dump(raw))
        status, err, out = self.points("a.json")
        self.assertEqual(status, 1)
        self.assertIn("found 1 of 2", err)
        self.assertFalse(out.exists())

    def test_a_numerics_cell_that_is_not_the_requested_value_is_refused(self):
        cells = design.proposed_cells

        def other(spec, units, inert, mapping=None):
            return tuple(
                (name, 11 if name == design.SUBSTEPS_COLUMN else value)
                for name, value in cells(spec, units, inert, mapping=mapping)
            )

        with mock.patch.object(design, "proposed_cells", other):
            status, err, out = self.points("a.json")
        self.assertEqual(status, 1)
        self.assertIn("points.numerics", err)
        self.assertFalse(out.exists())

    def test_an_inert_name_that_collides_with_a_design_column_is_refused(self):
        searched = self.spec.parameters.searched[0].name
        for name in (f"u_{searched}", design.SUBSTEPS_COLUMN):
            with self.subTest(name):
                raw = yaml.safe_load(MINI_STORE_SPEC.read_text())
                raw["inert_control"]["name"] = name
                spec = self.base / "collide.yaml"
                spec.write_text(yaml.safe_dump(raw, sort_keys=False))
                out = self.base / "collide.json"
                status, err = run(points_arguments(out, 7, rule=self.rule, spec=spec))
                self.assertEqual(status, 1)
                self.assertIn(name if name != design.SUBSTEPS_COLUMN else "SubSteps", err)
                self.assertFalse(out.exists())

    def test_the_output_is_created_exclusively(self):
        out = self.base / "taken.json"
        out.write_text("kept")
        with self.assertRaises(PlantError) as caught:
            plant.write_new(out, b"other")
        self.assertIn("--out", str(caught.exception))
        self.assertEqual(out.read_text(), "kept")

    def test_an_unexpected_exception_exits_2(self):
        with mock.patch.object(plant, "select_points", side_effect=RuntimeError("boom")):
            status, err, out = self.points("a.json")
        self.assertEqual(status, 2)
        self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
