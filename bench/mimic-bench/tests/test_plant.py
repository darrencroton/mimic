"""``plant points`` (:mod:`mimic_bench.plant`): the parameter vectors truths will be planted at.

* A known-good control reproduces, under design mapping 1, the one point a stored points file
  holds for the shipped ``sage16`` spec, the example rule and one seed.
* The two rules for a ``SubSteps`` range are the example rule but for the points' count and substeps,
  ``identifiable`` and the containment level, and ``plant points`` plants both.
* The selection function is checked on hand-built candidates: each rule rejects a candidate for its
  own reason and accepts a neighbour just on the other side of its threshold.
* The rule file is strict, the output is one set of bytes per seed, and the command refuses what it
  cannot plant with nothing written.

``plant build`` runs on a fake Mimic (:func:`common.fake_mimic_root`): the point is stored, run
through the ``run`` command and built, and the documents are read back through the loaders. The
known-bad controls each corrupt a copy of the planted store, or the command line, and expect exit 1
with ``--out`` absent.
"""

import contextlib
import copy
import dataclasses
import hashlib
import io
import json
import math
import os
import re
import shlex
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import scipy
import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.cli as cli  # noqa: E402
import mimic_bench.plant as plant  # noqa: E402
import mimic_bench.posterior_agreement as posterior_agreement_module  # noqa: E402
import mimic_bench.region as region_module  # noqa: E402
from common import (  # noqa: E402
    BENCH_DIR,
    FAKE_MIMIC_MODE,
    FAKE_MIMIC_RUNS,
    MINI_STORE_SPEC,
    REPO_ROOT,
    class_tmp_path,
    fake_calibration_mimic_script,
    fake_mimic_root,
    in_process_mimic,
    process_tmp_path,
    tmp_path,
    write_proposed_design,
)
from mimic_bench import design  # noqa: E402
from mimic_bench.calibration_spec import STORE_ENV, load_calibration_spec  # noqa: E402
from mimic_bench.component_contracts import target_columns  # noqa: E402
from mimic_bench.fit_definition import load_fit_definition  # noqa: E402
from mimic_bench.multi_emulator import EmulateResult, load_emulator  # noqa: E402
from mimic_bench.plant import (  # noqa: E402
    PlantError,
    PlantRule,
    check_planted,
    load_rule,
    parse_rule,
    planted_documents,
    read_point,
    select_points,
)
from mimic_bench.posterior import (  # noqa: E402
    DEFAULT_LEVELS,
    TRUTH_SUBSTEPS,
    PosteriorError,
    read_truth,
)
from mimic_bench.reduction import reducer_set_identity  # noqa: E402
from mimic_bench.region import emulator_training, implausibility  # noqa: E402
from mimic_bench.runfile import parse_template  # noqa: E402
from mimic_bench.scoring import score  # noqa: E402
from mimic_bench.store import plan_runs  # noqa: E402
from mimic_bench.store_designs import stored_design  # noqa: E402
from mimic_bench.store_files import StoreLock  # noqa: E402
from mimic_bench.store_inputs import Lineage, write_lineage  # noqa: E402
from mimic_bench.training import NO_REDUCTION, UNVERIFIED, run_columns  # noqa: E402
from mimic_bench.validation import ValidationError, validation_path  # noqa: E402

SAGE16_SPEC = BENCH_DIR / "specs" / "sage16-calibration.yaml"
SAGE26_SPEC = BENCH_DIR / "specs" / "sage26-calibration.yaml"
SHAM_SPEC = BENCH_DIR / "specs" / "sham-calibration.yaml"
EXAMPLE_RULE = BENCH_DIR / "specs" / "sage16-plant-rule.yaml"
RANGE_RULES = (
    # (the rule, the spec with a SubSteps range it is for)
    ("sage16-substeps-plant-rule.yaml", "sage16-substeps-calibration.yaml"),
    ("sage26-millennium-plant-rule.yaml", "sage26-millennium-calibration.yaml"),
)
"""The shipped plant rules over a SubSteps range, under ``specs/``."""
SEED = 1327570842907815265938988023227171616451694205381
"""Fixed integer seed for the mapping-1 control."""

CONTROL = {
    "P1": {
        "candidate_index": 62,
        "inert": 0.6213571690022945,
        "unit": [
            0.10867846850305796,
            0.6163111496716738,
            0.2471677055582404,
            0.45081943180412054,
            0.5540941646322608,
            0.18461942486464977,
            0.7366087501868606,
            0.4675629734992981,
            0.5620678653940558,
            0.2671540565788746,
            0.6672252081334591,
            0.4171098256483674,
        ],
        "physical": [
            0.0018222352674827746,
            3.3977408999056,
            1.2026875142998479,
            0.25607652680426396,
            0.17853018541646437,
            0.004434312417875917,
            0.032125958746882136,
            0.0013218676088481867,
            0.026032423158333828,
            0.16029243394732476,
            0.3668900832533837,
            0.7946763432808029,
        ],
    },
}
"""The point :func:`mimic_bench.plant.points_document` gives the shipped spec, the example rule and
:data:`SEED` under mapping 1 (62 of 63 candidates rejected), in the venv's scipy 1.18.1 and numpy
2.3.4: the 12 searched parameters' unit and physical values in spec order. The spec holds SubSteps,
so the point has no ``numerics`` coordinate."""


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
    """The shipped spec, the example rule and the fixed seed give the stored points."""

    def test_known_good_the_stored_points_are_reproduced_under_mapping_1(self):
        spec = load_calibration_spec(SAGE16_SPEC, REPO_ROOT)
        rule, _ = load_rule(EXAMPLE_RULE, spec)
        document = plant.points_document(spec, rule, SEED, 1)
        self.assertEqual(document["mapping"], 1)
        self.assertEqual(sum(sum(r.values()) for r in document["rejections"].values()), 62)
        self.assertEqual([p["label"] for p in document["points"]], list(CONTROL))
        for point in document["points"]:
            want = CONTROL[point["label"]]
            self.assertEqual(point["candidate_index"], want["candidate_index"])
            self.assertNotIn("numerics", point)
            self.assertEqual(point["inert"]["unit"], want["inert"])
            self.assertEqual(list(point["unit"].values()), want["unit"])
            # A physical value is its unit coordinate mapped through the parameter's scale, and a
            # log scale's last bit is the C library's logarithm and exponential, which can differ by
            # one unit in the last place between platforms; the unit coordinates are exact.
            physical = list(point["physical"].values())
            self.assertEqual(len(physical), len(want["physical"]))
            for got, expected in zip(physical, want["physical"], strict=True):
                self.assertTrue(
                    math.isclose(got, expected, rel_tol=1e-14, abs_tol=0.0), (got, expected)
                )

    def test_the_example_rule_loads_through_the_reader(self):
        spec = load_calibration_spec(SAGE16_SPEC, REPO_ROOT)
        rule, _ = load_rule(EXAMPLE_RULE, spec)
        self.assertEqual((rule.count, rule.numerics, rule.fixed), (1, (), None))
        self.assertEqual(rule.identifiable, ("SfrEfficiency", "BlackHoleGrowthRate"))


class TestRangeRules(unittest.TestCase):
    """The shipped rules over a SubSteps range, against the example rule and their specs."""

    @classmethod
    def setUpClass(cls):
        specs = BENCH_DIR / "specs"
        with mock.patch.dict(os.environ):
            os.environ.pop(STORE_ENV, None)
            cls.rules = [
                (specs / rule, load_calibration_spec(specs / spec, REPO_ROOT))
                for rule, spec in RANGE_RULES
            ]

    def test_only_the_points_identifiable_and_the_level_differ_from_the_example_rule(self):
        """The declared differences have their stated values, and with them set to the example
        rule's the two files are equal, so the domain, distances and every other bound are too."""
        example = yaml.safe_load(EXAMPLE_RULE.read_text())
        for path, _ in self.rules:
            with self.subTest(path.name):
                raw = yaml.safe_load(path.read_text())
                points, recovery = raw["points"], raw["gates"]["recovery"]
                self.assertEqual(raw["identifiable"], ["SfrEfficiency", "QuasarModeEfficiency"])
                self.assertEqual((points["count"], points.pop("numerics")), (2, [1, 200]))
                self.assertEqual(recovery["containment_level"], 0.9974)
                raw["identifiable"] = example["identifiable"]
                points["count"] = example["points"]["count"]
                recovery["containment_level"] = example["gates"]["recovery"]["containment_level"]
                self.assertEqual(raw, example)

    def test_the_level_is_the_posteriors_and_its_comment_states_these_chances(self):
        """With n searched parameters placed independently at two points, all pass a level p with
        probability p^(2n): 0.08 at 0.90 and 0.94 at 0.9974 for n = 12, and 0.92 at 0.9974 for
        n = 15."""
        counts = [len(spec.parameters.searched) for _, spec in self.rules]
        self.assertEqual(counts, [12, 15])
        chances = [round(p ** (2 * n), 2) for p, n in ((0.90, 12), (0.9974, 12), (0.9974, 15))]
        self.assertEqual(chances, [0.08, 0.94, 0.92])
        stated = (
            "all twelve of sage16's would pass 0.90 at both points about 8% of the time and 0.9974 "
            "about 94% (92% for sage26's fifteen)"
        )
        for path, _ in self.rules:
            with self.subTest(path.name):
                words = " ".join(path.read_text().replace("#", " ").split())
                self.assertIn(stated, words)
                level = plant.parse_gates(yaml.safe_load(path.read_text())["gates"])
                self.assertIn(level.containment_level, DEFAULT_LEVELS)

    def test_plant_points_accepts_each_rule_and_plants_inside_its_domain(self):
        for path, spec in self.rules:
            with self.subTest(path.name):
                out = tmp_path(self) / "points.json"
                status, err = run(points_arguments(out, 7, rule=path, spec=spec.source))
                self.assertEqual(status, 0, err)
                points = json.loads(out.read_text())["points"]
                self.assertEqual([point["numerics"] for point in points], [1, 200])
                searched = {p.name: p.range for p in spec.parameters.searched}
                for point in points:
                    self.assertEqual(list(point["unit"]), list(searched))
                    for name, (low, high) in searched.items():
                        self.assertTrue(0.1 <= point["unit"][name] <= 0.9, name)
                        self.assertTrue(low <= point["physical"][name] <= high, name)

    def test_the_example_rule_is_refused_against_a_spec_with_a_range(self):
        for _, spec in self.rules:
            with self.assertRaisesRegex(PlantError, "points.numerics: missing"):
                load_rule(EXAMPLE_RULE, spec)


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
        ("numerics missing", lambda r: r["points"].pop("numerics"), "points.numerics"),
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

    def test_a_spec_with_no_substeps_range_has_no_numerics_and_refuses_them(self):
        fixed = tmp_path(self) / "fixed.yaml"
        raw = yaml.safe_load(MINI_STORE_SPEC.read_text())
        raw["substeps"] = {"fixed": 10}
        fixed.write_text(yaml.safe_dump(raw, sort_keys=False))
        for path in (fixed, SAGE26_SPEC, SHAM_SPEC):
            with self.subTest(path.name):
                spec = load_calibration_spec(path, REPO_ROOT)
                self.assertIsNone(plant.substeps_range(spec))
                raw = valid_rule(spec)
                del raw["points"]["numerics"]
                self.assertEqual(parse_rule(raw, spec).numerics, ())
                raw["points"]["numerics"] = [10, 20]
                with self.assertRaisesRegex(PlantError, "points.numerics"):
                    parse_rule(raw, spec)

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
        self.rule_read, _ = load_rule(self.rule, self.spec)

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
        self.assertEqual(document["sobol"], {"dimension": 13, "candidates": 1024})
        names = [p.name for p in self.spec.parameters.searched]
        for point in document["points"]:
            self.assertEqual(list(point["physical"]), names)

    def test_the_mappings_give_the_same_candidates_and_differ_where_they_map(self):
        one, two = (plant.points_document(self.spec, self.rule_read, 7, m) for m in (1, 2))
        self.assertEqual((one["mapping"], two["mapping"]), (1, 2))
        linear_scaled = [p.name for p in self.spec.parameters.searched if p.scale == "linear"]
        log_scaled = [p.name for p in self.spec.parameters.searched if p.scale == "log"]
        self.assertTrue(linear_scaled)
        for left, right in zip(one["points"], two["points"], strict=True):
            self.assertEqual(left["candidate_index"], right["candidate_index"])
            self.assertEqual(left["unit"], right["unit"])
            self.assertNotEqual(left["u_numerics_drawn"], right["u_numerics_drawn"])
            for name in linear_scaled:  # a linear parameter maps the same under both mappings
                self.assertEqual(left["physical"][name], right["physical"][name], name)
        self.assertTrue(
            any(
                left["physical"][name] != right["physical"][name]
                for left, right in zip(one["points"], two["points"], strict=True)
                for name in log_scaled
            )
        )

    def test_a_spec_with_no_substeps_range_is_planted_with_no_numerics_coordinate(self):
        for path in (SAGE26_SPEC, SHAM_SPEC):
            with self.subTest(path.name):
                spec = load_calibration_spec(path, REPO_ROOT)
                names = [p.name for p in spec.parameters.searched]
                raw = valid_rule(spec)
                del raw["points"]["numerics"]
                rule = self.base / "no-range-rule.yaml"
                rule.write_text(yaml.safe_dump(raw))
                out = self.base / f"{path.stem}.json"
                status, err = run(points_arguments(out, 7, rule=rule, spec=path))
                self.assertEqual(status, 0, err)
                points = json.loads(out.read_text())["points"]
                self.assertEqual(len(points), 2)
                for point in points:
                    self.assertEqual(list(point["physical"]), names)
                    self.assertNotIn("numerics", point)
                    self.assertNotIn("u_numerics_drawn", point)

    def test_a_point_outside_its_range_is_refused_before_any_run(self):
        first = self.spec.parameters.searched[0]
        low, high = first.range
        cells = design.proposed_cells
        for label, value in (
            ("below", float(np.nextafter(low, -np.inf))),
            ("above", float(np.nextafter(high, np.inf))),
        ):

            def outside(spec, units, inert, mapping=None):
                return tuple(
                    (name, value if name == first.name else cell)
                    for name, cell in cells(spec, units, inert, mapping=mapping)
                )

            with self.subTest(label):
                with mock.patch.object(design, "proposed_cells", outside):
                    status, err, out = self.points(f"{label}.json")
                self.assertEqual(status, 1)
                self.assertIn(first.name, err)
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


FIT = {
    "name": "plant fit",
    "statistics": [
        {
            "name": "smf_z0",
            "weight": 1,
            "sigma_disc": 0.1,
            "error_model": {"kind": "table_linear", "column": "sigma_phi"},
            "mask": {"centres": [9.55, 10.05, 10.55]},
        },
        {
            "name": "sfrd",
            "weight": 2,
            "sigma_disc": 0.2,
            "error_model": {
                "kind": "table_sum",
                "columns": ["err_poisson", "err_cosmic_variance", "err_agn"],
            },
            "mask": {"snapshots": [63, 58]},
        },
    ],
    "implausibility_cut": 3,
}
FILES = ("spec.yaml", "fit.yaml", "truth.yaml")


def invoke(root, *arguments):
    """``cli.main(arguments)`` on the fake Mimic ``root``: status, standard output and error."""
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.object(cli, "REPO_ROOT", root):
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = cli.main(list(arguments))
    return status, out.getvalue(), err.getvalue()


class BuildCase(unittest.TestCase):
    """A fake Mimic root, a spec and fit on it, and the planted point of each design mapping, run
    and built; a test that stores or corrupts anything does so in a store of its own."""

    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(in_process_mimic())
        cls.base = class_tmp_path(cls)
        raw = yaml.safe_load(MINI_STORE_SPEC.read_text())
        raw["store"] = str(cls.base / "store")
        cls.spec_path = cls.base / "spec.yaml"
        cls.spec_path.write_text(yaml.safe_dump(raw, sort_keys=False))
        cls.root = fake_mimic_root(
            cls.base, fake_calibration_mimic_script(), calibration_spec=cls.spec_path
        )
        cls.fit_path = cls.base / "fit.yaml"
        cls.fit_path.write_text(yaml.safe_dump(FIT, sort_keys=False))
        cls.spec = load_calibration_spec(cls.spec_path, cls.root)
        cls.fit = load_fit_definition(cls.fit_path, cls.spec)
        rule = cls.base / "rule.yaml"
        rule.write_text(yaml.safe_dump(valid_rule(cls.spec)))
        cls.real_bytes = [path.read_bytes() for path in (cls.spec_path, cls.fit_path)]
        cls.points, cls.stores, cls.outs, cls.built = {}, {}, {}, {}
        for mapping in (1, 2):
            points = cls.points[mapping] = cls.base / f"points-{mapping}.json"
            arguments = points_arguments(points, 7, rule=rule, spec=cls.spec_path)
            assert invoke(cls.root, *arguments)[0] == 0
            if mapping != design.MAPPING_VERSION:  # the command writes the current mapping only
                document = json.loads(points.read_text())
                document.update(plant.points_document(cls.spec, load_rule(rule, cls.spec)[0], 7, 1))
                points.write_text(json.dumps(document))
            store = cls.stores[mapping] = cls.base / f"planted-{mapping}"
            out = cls.outs[mapping] = cls.base / f"out-{mapping}"
            first = cls.build(points, store, out)
            assert first[0] == 0 and not out.exists(), first
            arguments = ["--store", str(store), "run", "--spec", str(cls.spec_path)]
            status, _, err = invoke(cls.root, *arguments, "--set", "plant-p1", "--workers", "1")
            assert status == 0, err
            built = cls.built[mapping] = cls.build(points, store, out)
            assert built[0] == 0, built

    @classmethod
    def build(cls, points, store, out, *, spec=None, fit=None, point="P1", leading=()):
        return invoke(
            cls.root,
            *leading,
            "plant",
            "build",
            "--spec",
            str(spec or cls.spec_path),
            "--fit",
            str(fit or cls.fit_path),
            "--points",
            str(points),
            "--point",
            point,
            "--planted-store",
            str(store),
            "--out",
            str(out),
        )

    def planted_store(self, mapping=2):
        """A copy of the planted store that has run its point, for a test to corrupt."""
        copy_of = tmp_path(self) / "planted"
        shutil.copytree(self.stores[mapping], copy_of)
        return copy_of

    def key(self, store):
        [key] = [path.name for path in (store / "runs").iterdir()]
        return key

    def run_columns(self, mapping=2):
        store = self.stores[mapping]
        return run_columns(self.spec, store, self.key(store), ["smf_z0", "sfrd"])

    @staticmethod
    def positions(spec, fit, index):
        """The positions, among its statistic's columns, of the columns ``fit`` masks."""
        name = fit.statistics[index].name
        labels = [
            c.label for c in target_columns(next(s for s in spec.statistics if s.name == name))
        ]
        return [labels.index(label) for label in fit.statistics[index].mask]

    def loaded(self, out):
        spec = load_calibration_spec(out / "spec.yaml", self.root)
        return spec, load_fit_definition(out / "fit.yaml", spec)


class TestBuild(BuildCase):
    """The known-good control: the documents of a run point, as loaded."""

    def test_the_planted_fit_observes_the_run_exactly_with_the_real_sigmas_and_scores_zero(self):
        planted_spec, planted_fit = self.loaded(self.outs[2])
        run = self.run_columns()
        for real, planted in zip(self.fit.statistics, planted_fit.statistics, strict=True):
            statistic = next(s for s in planted_spec.statistics if s.name == real.name)
            labels = [column.label for column in target_columns(statistic)]
            positions = [labels.index(label) for label in planted.mask]
            self.assertEqual(
                [(o.value, o.sigma) for o in planted.observed],
                [
                    (run.statistics[real.name][i].y, o.sigma)
                    for i, o in zip(positions, real.observed, strict=True)
                ],
            )
            self.assertEqual((planted.sigma_disc, planted.error_model.name), (0, "column_sigmas"))
            self.assertEqual(statistic.target.run, run.key)
        self.assertEqual(len(planted_fit.statistics[0].mask), 3)
        names = [statistic.name for statistic in planted_fit.statistics]
        planted_run = run_columns(planted_spec, self.stores[2], run.key, names)
        self.assertEqual(score(planted_fit, planted_run).total, 0.0)

    def test_the_planted_spec_keeps_the_reducer_set_and_the_real_store_and_the_fit_is_new(self):
        planted_spec, planted_fit = self.loaded(self.outs[2])
        self.assertEqual(reducer_set_identity(planted_spec), reducer_set_identity(self.spec))
        self.assertEqual(planted_spec.store, self.spec.store)
        self.assertNotEqual(planted_fit.identity, self.fit.identity)
        self.assertEqual(planted_fit.name, "plant fit-planted-p1")
        raw, real = (
            yaml.safe_load(path.read_text())
            for path in (self.outs[2] / "spec.yaml", self.spec_path)
        )
        rest = lambda document: {
            k: v for k, v in document.items() if k != "statistics"
        }  # noqa: E731
        self.assertEqual(rest(raw), rest(real))

    def test_the_truth_is_the_points_physical_values_and_the_inert_one(self):
        point = json.loads(self.points[2].read_text())["points"][0]
        planted_spec, _ = self.loaded(self.outs[2])
        values, _, substeps = read_truth(
            self.outs[2] / "truth.yaml",
            planted_spec.parameters.searched,
            planted_spec.inert_control,
        )
        self.assertEqual(values, {**point["physical"], "InertControl": point["inert"]["physical"]})
        self.assertEqual(substeps, point["numerics"])

    def test_it_prints_the_commands_that_follow_with_the_points_arguments_filled_in(self):
        document = json.loads(self.points[2].read_text())
        substeps, out = str(document["points"][0]["numerics"]), self.outs[2]
        shown = (shlex.split(line) for line in self.built[2][1].splitlines())
        commands = [words for words in shown if words[:1] == ["mimic-bench.py"]]
        self.assertEqual(
            [c[1] for c in commands], ["emulate", "region", "sensitivity", "benchmark", "plant"]
        )

        def option(command, name):
            return command[command.index(name) + 1] if name in command else None

        emulate, region, sensitivity, benchmark, score = commands
        for command in (emulate, region, sensitivity, benchmark, score):
            self.assertEqual(option(command, "--spec"), str(out / "spec.yaml"))
        self.assertEqual(option(region, "--truth"), str(out / "truth.yaml"))
        self.assertEqual(option(score, "--truth"), str(out / "truth.yaml"))
        self.assertEqual(
            [option(c, "--substeps") for c in commands], [None, substeps, substeps, None, None]
        )
        self.assertEqual(
            (option(score, "--points"), option(score, "--point"), option(score, "--rule")),
            (str(self.points[2].resolve()), "P1", document["rule"]["path"]),
        )

    def test_a_second_build_of_the_point_gives_the_same_documents_and_fit_identity(self):
        again = self.base / "again"
        status, _, err = self.build(self.points[2], self.stores[2], again)
        self.assertEqual(status, 0, err)
        self.assertEqual(self.loaded(again)[1].identity, self.loaded(self.outs[2])[1].identity)
        for name in FILES:
            self.assertEqual((again / name).read_bytes(), (self.outs[2] / name).read_bytes())

    def test_each_form_of_mask_is_rewritten_in_its_own_form_at_the_same_positions(self):
        for form, statistic, mask in (
            ("centres", 0, None),
            ("columns", 0, ["[9.5, 9.6)", "[10, 10.1)"]),
            ("snapshots", 1, [63]),
        ):
            with self.subTest(form):
                fit_path, out = self.fit_path, self.outs[2]
                if mask is not None:
                    raw = copy.deepcopy(FIT)
                    raw["statistics"][statistic]["mask"] = {form: mask}
                    fit_path = self.base / f"fit-{form}.yaml"
                    fit_path.write_text(yaml.safe_dump(raw, sort_keys=False))
                    out = self.base / f"out-{form}"
                    status, _, err = self.build(self.points[2], self.stores[2], out, fit=fit_path)
                    self.assertEqual(status, 0, err)
                written = yaml.safe_load((out / "fit.yaml").read_text())
                self.assertEqual(list(written["statistics"][statistic]["mask"]), [form])
                real = load_fit_definition(fit_path, self.spec)
                planted_spec, planted = self.loaded(out)
                self.assertEqual(
                    self.positions(planted_spec, planted, statistic),
                    self.positions(self.spec, real, statistic),
                )

    def test_the_real_spec_and_fit_files_are_byte_identical_after_the_commands(self):
        self.assertEqual(
            [path.read_bytes() for path in (self.spec_path, self.fit_path)], self.real_bytes
        )


class TestStoredPoint(BuildCase):
    """The point is a proposed set of the planted store, under the mapping its file records."""

    def stored_row(self, mapping):
        planted = dataclasses.replace(self.spec, declared_store=self.stores[mapping])
        [row] = stored_design(planted, self.stores[mapping], "plant-p1").rows
        return row

    def planned(self, mapping):
        """The cells and run key the point plans under ``mapping`` (the stored run's binary and
        inputs), from the unit coordinates the points file records."""
        point = json.loads(self.points[1].read_text())["points"][0]
        low, high = self.spec.substeps.range
        drawn = design.substeps_drawn_unit(low, high, point["numerics"], mapping)
        units = [*point["unit"].values(), drawn]
        cells = design.proposed_cells(self.spec, units, point["inert"]["unit"], mapping=mapping)
        store = self.stores[1]
        record = json.loads((store / "runs" / self.key(store) / "record.json").read_text())
        row = design.SobolRow("plant-p1-0000", cells, 1)
        one = design.SobolDesign(
            "plant-p1", tuple(design.sobol_columns(self.spec)), (row,), mapping
        )
        template = parse_template(self.spec.template.read_bytes(), self.spec.template)
        fields = record["key_fields"]
        [run] = plan_runs(
            self.spec, template, one, fields["executable_sha256"], fields["inputs_sha256"]
        )
        return cells, run.key

    def test_it_is_one_kept_row_in_the_planted_store_and_the_specs_store_gains_nothing(self):
        point = json.loads(self.points[2].read_text())["points"][0]
        row = self.stored_row(2)
        self.assertEqual((row.row_id, row.keep), ("plant-p1-0000", 1))
        self.assertEqual(row.value("InertControl"), point["inert"]["physical"])
        for name, value in point["physical"].items():
            self.assertEqual(row.value(name), value)
        self.assertFalse(self.spec.store.exists())

    def test_a_points_file_of_mapping_1_is_rebuilt_under_mapping_1_not_the_default(self):
        self.assertEqual(design.MAPPING_VERSION, 2)
        cells_1, key_1 = self.planned(1)
        cells_2, key_2 = self.planned(2)
        self.assertEqual(self.stored_row(1).cells, cells_1)  # known good
        self.assertEqual(self.key(self.stores[1]), key_1)
        self.assertNotEqual(cells_1, cells_2)  # known bad: what the default would have stored
        self.assertNotEqual(key_1, key_2)


class TestRefusals(BuildCase):
    """Each known-bad control exits 1 and leaves ``--out`` absent."""

    def refuse(self, store, *, points=None, out=None, **options):
        out = out or self.base / "refused"
        status, _, err = self.build(points or self.points[2], store, out, **options)
        self.assertEqual(status, 1, err)
        self.assertFalse(out.exists())
        self.assertEqual(list(out.parent.glob(".*.partial")), [])
        return err

    def test_without_a_run_it_prints_the_run_command_and_writes_nothing_else(self):
        store, out = self.base / "fresh store", self.base / "fresh-out"  # a path with a space
        for _ in range(2):  # storing the same point again is accepted
            status, printed, err = self.build(self.points[2], store, out)
            self.assertEqual(status, 0, err)
        command = printed.strip().splitlines()[-1].split("build again: ", 1)[1]
        self.assertEqual(
            shlex.split(command),
            ["mimic-bench.py", "--store", str(store), "run", "--spec", str(self.spec_path)]
            + ["--set", "plant-p1"],
        )
        self.assertFalse(out.exists())
        self.assertEqual(
            sorted(path.name for path in (store / "designs").iterdir()),
            ["plant-p1.csv", "plant-p1.json"],
        )
        self.assertFalse((store / "runs").exists())

    def test_a_reduction_under_another_reducer_set_identity_is_refused(self):
        store = self.planted_store()
        directory = store / "runs" / self.key(store)
        [reduction] = (directory / "reductions").iterdir()
        reduction.rename(reduction.with_name("0" * 64 + ".json"))
        record = json.loads((directory / "record.json").read_text())
        record["reductions"] = {"0" * 64: next(iter(record["reductions"].values()))}
        (directory / "record.json").write_text(json.dumps(record))
        self.assertIn(NO_REDUCTION, self.refuse(store))

    def test_a_run_whose_latest_attempt_is_not_verified_is_refused(self):
        store = self.planted_store()
        path = store / "runs" / self.key(store) / "record.json"
        record = json.loads(path.read_text())
        record["attempts"][-1]["status"] = "unverified"
        path.write_text(json.dumps(record))
        self.assertIn(UNVERIFIED, self.refuse(store))

    def test_a_masked_column_with_no_value_in_the_run_is_refused_naming_the_statistic(self):
        store = self.planted_store()
        [path] = (store / "runs" / self.key(store) / "reductions").iterdir()
        document = json.loads(path.read_text())
        document["statistics"]["sfrd"]["density"][0] = None  # snapshot 63, masked
        path.write_text(json.dumps(document))
        err = self.refuse(store)
        self.assertIn("sfrd", err)
        self.assertIn("snap063", err)

    def test_a_planted_store_or_out_in_either_calibration_store_is_refused_before_storing(self):
        declared, other = self.spec.store, self.base / "other"
        elsewhere = self.base / "planted-3"
        flag = ("--store", str(other))  # the effective store; the spec still declares `declared`
        for label, planted, out, leading, option in (
            ("equal", declared, None, (), "--planted-store"),
            ("nested", declared / "nested", None, (), "--planted-store"),
            ("out inside", elsewhere, declared / "out", (), "--out"),
            ("declared, overridden", declared, None, flag, "--planted-store"),
            ("effective, overridden", other, None, flag, "--planted-store"),
            ("out is declared, overridden", elsewhere, declared, flag, "--out"),
        ):
            with self.subTest(label):
                self.assertIn(option, self.refuse(planted, out=out, leading=leading))
                for path in (declared, other, elsewhere):
                    self.assertFalse(path.exists())

    def test_the_same_directory_under_another_spelling_is_refused(self):
        declared = self.spec.store
        declared.mkdir()
        self.addCleanup(shutil.rmtree, declared)
        spelled = declared.with_name(declared.name.upper())
        if not spelled.exists():
            self.skipTest("the test volume is case-sensitive: no other spelling of the store")
        for planted, out, option in (
            (spelled, None, "--planted-store"),
            (spelled / "nested", None, "--planted-store"),
            (self.base / "planted-3", spelled / "out", "--out"),
        ):
            with self.subTest(option, planted=planted):
                self.assertIn(option, self.refuse(planted, out=out))
                self.assertEqual(list(declared.iterdir()), [])
                self.assertFalse((self.base / "planted-3").exists())

    def test_a_planted_store_at_or_inside_out_is_refused_before_storing(self):
        out = self.base / "out-with-store"
        for planted in (out, out / "planted"):
            with self.subTest(planted=planted):
                self.assertIn("--planted-store", self.refuse(planted, out=out))
                self.assertFalse(out.exists())

    def test_a_spec_with_a_null_store_is_checked_against_the_store_in_effect_only(self):
        """The store ``--store`` or the environment names is the only calibration store; the
        spec file declares none."""
        spec = dataclasses.replace(self.spec, declared_store=self.base / "in-effect")
        raw = {"store": None}
        plant.check_outside_stores(
            spec, raw, self.spec_path, self.base / "planted", self.base / "o"
        )
        with self.assertRaisesRegex(PlantError, "--planted-store"):
            plant.check_outside_stores(
                spec, raw, self.spec_path, self.base / "in-effect" / "p", self.base / "o"
            )

    def test_a_case_variant_of_an_absent_calibration_store_is_refused_before_storing(self):
        spelled = self.spec.store.with_name(self.spec.store.name.upper())
        self.assertFalse(self.spec.store.exists())
        for label, planted, out, option in (
            ("planted store", spelled, None, "--planted-store"),
            ("planted store beneath it", spelled / "nested", None, "--planted-store"),
            ("out beneath it", self.base / "planted-3", spelled / "out", "--out"),
        ):
            with self.subTest(label):
                with mock.patch.object(plant, "store_proposed_set") as stored:
                    self.assertIn(option, self.refuse(planted, out=out))
                stored.assert_not_called()
                self.assertFalse(spelled.exists())

    def test_a_malformed_points_file_is_refused_naming_the_field(self):
        def drop(*path):
            def change(point):
                for key in path[:-1]:
                    point = point[key]
                del point[path[-1]]

            return change

        def put(key, value):
            return lambda point: point.update({key: value})

        for field, change in (
            ("inert.unit", drop("inert", "unit")),
            ("inert.physical", drop("inert", "physical")),
            ("physical", put("physical", [])),
            ("u_numerics_drawn", put("u_numerics_drawn", None)),
            ("unit", put("unit", {"Yield": "high"})),
        ):
            with self.subTest(field):
                document = json.loads(self.points[2].read_text())
                change(document["points"][0])
                points = self.base / "malformed.json"
                points.write_text(json.dumps(document))
                self.assertIn(field, self.refuse(self.base / "never", points=points))
                self.assertFalse((self.base / "never").exists())

    def test_a_points_file_of_another_spec_is_refused_before_storing(self):
        other = self.base / "other-spec.yaml"
        other.write_bytes(self.spec_path.read_bytes() + b"# another file\n")
        store = self.base / "never"
        self.assertIn("spec.sha256", self.refuse(store, spec=other))
        self.assertFalse(store.exists())

    def test_a_point_the_recorded_mapping_cannot_reproduce_is_refused_before_storing(self):
        document = json.loads(self.points[1].read_text())
        document["mapping"] = 2  # the values were made under mapping 1
        points = self.base / "wrong-mapping.json"
        points.write_text(json.dumps(document))
        store = self.base / "never"
        self.assertIn("--points", self.refuse(store, points=points))
        self.assertFalse(store.exists())

    def test_a_label_that_is_not_a_point_of_the_file_is_refused(self):
        for point in ("P9", "first"):
            with self.subTest(point):
                self.assertIn("--point", self.refuse(self.base / "never", point=point))

    def test_a_different_proposed_set_under_the_name_stays_refused(self):
        store = self.planted_store(2)
        before = (store / "designs" / "plant-p1.csv").read_bytes()
        self.refuse(store, points=self.points[1])
        self.assertEqual((store / "designs" / "plant-p1.csv").read_bytes(), before)

    def test_a_statistic_whose_edges_are_not_under_bins_edges_is_refused_naming_it(self):
        point = read_point(self.points[2], self.spec_path, self.spec, "P1")
        raw = yaml.safe_load(self.spec_path.read_text())
        raw["statistics"][0]["binning"] = raw["statistics"][0].pop("bins")
        with self.assertRaises(PlantError) as caught:
            planted_documents(
                self.spec, self.fit, raw, FIT, self.run_columns(), point, self.stores[2]
            )
        self.assertIn("smf_z0", str(caught.exception))
        self.assertIn("bins.edges", str(caught.exception))

    def test_a_bins_mapping_shared_with_a_held_back_statistic_is_not_rewritten(self):
        point = read_point(self.points[2], self.spec_path, self.spec, "P1")
        raw = yaml.safe_load(self.spec_path.read_text())
        raw["statistics"].append({**raw["statistics"][0], "name": "held", "held_back": True})
        documents = planted_documents(
            self.spec, self.fit, raw, FIT, self.run_columns(), point, self.stores[2]
        )
        fitted, held = documents[0]["statistics"][0], documents[0]["statistics"][-1]
        self.assertEqual(held["bins"], raw["statistics"][0]["bins"])
        self.assertNotEqual(fitted["bins"]["edges"], held["bins"]["edges"])


class TestControls(BuildCase):
    """Each control check refuses a planted calibration that breaks it."""

    def checked(self, run=None, truth=None):
        planted_spec, planted_fit = self.loaded(self.outs[2])
        point = read_point(self.points[2], self.spec_path, self.spec, "P1")
        check_planted(
            self.fit,
            planted_spec,
            planted_fit,
            run or self.run_columns(),
            point,
            truth or self.outs[2] / "truth.yaml",
        )

    def test_the_written_documents_pass_their_own_checks(self):
        self.checked()

    def test_a_run_that_differs_from_the_planted_values_is_refused_naming_the_statistic(self):
        run = self.run_columns()
        [first, *rest] = run.statistics["sfrd"]
        moved = {**run.statistics, "sfrd": (dataclasses.replace(first, y=first.y + 1.0), *rest)}
        with self.assertRaises(PlantError) as caught:
            self.checked(dataclasses.replace(run, statistics=moved))
        self.assertIn("sfrd", str(caught.exception))

    def test_a_run_of_another_reducer_set_identity_is_refused(self):
        run = dataclasses.replace(self.run_columns(), reducer_set_identity="0" * 64)
        with self.assertRaises(PlantError) as caught:
            self.checked(run)
        self.assertIn("reducer-set identity", str(caught.exception))

    def test_a_truth_that_is_not_the_points_is_refused(self):
        truth = yaml.safe_load((self.outs[2] / "truth.yaml").read_text())
        truth["Yield"] *= 1.01
        path = self.base / "truth.yaml"
        path.write_text(yaml.safe_dump(truth, sort_keys=False))
        with self.assertRaises(PlantError) as caught:
            self.checked(truth=path)
        self.assertIn("Yield", str(caught.exception))


GATES = plant.parse_gates(yaml.safe_load(EXAMPLE_RULE.read_text())["gates"])
"""The example rule's gates: width 0.80, chi^2 per bin 1.5, sigma 3.0, inert total index 0.01 and
width 0.80, containment level 0.90."""


def fragments():
    """Hand-built posterior, benchmark and sensitivity records on which every clause passes: three
    searched parameters, ``a`` (identifiable), ``b`` (constrained) and ``c`` (neither), the inert
    ``Inert``; every truth at the posterior's median."""

    def row(name, width, inert=False):
        return {
            "name": name,
            "inert": inert,
            "intervals": [{"level": 0.9, "width_fraction_of_searched_range": width}],
            "truth": {
                "physical": 1.0,
                "unit": 0.5,
                "q": 0.5,
                "q_first_half": 0.5,
                "q_second_half": 0.5,
            },
        }

    def column(residual):
        return {"statistic": "s", "label": f"[{residual})", "residual": residual}

    posterior = {
        "levels": [0.68, 0.9, 0.9974],
        "inert": {"name": "Inert", "input": "u_Inert"},
        "convergence": {"converged": True, "estimator": "tau ..."},
        "summary": {
            "parameters": [row("a", 0.5), row("b", 0.5), row("c", 0.5), row("Inert", 0.9, True)]
        },
    }
    benchmark = {
        "constrained": ["b"],
        "best": {"score": 1.0, "score_breakdown": {"columns": [column(0.5), column(-0.5)]}},
        "agreement": {
            "spread": 1.0,
            "allowed": 1.5,
            "scores_agree": True,
            "parameters": [{"name": "b", "spread": 0.1, "interval_68_width": 0.2}],
        },
    }
    inputs = [{"input": "u_a", "total": 0.5}, {"input": "u_Inert", "total": 0.001}]
    sensitivity = {"statistics": [{"name": "s", "columns": [{"label": "x", "inputs": inputs}]}]}
    return {"posterior": posterior, "benchmark": benchmark, "sensitivity": sensitivity}


def judged(records, second=1.0, identifiable=("a",)):
    """plant.score_gates on the records against GATES, implausibility cut 3, with ``second`` the
    planted point's second-largest implausibility."""
    return plant.score_gates(
        records["posterior"],
        records["benchmark"],
        records["sensitivity"],
        GATES,
        list(identifiable),
        3.0,
        second,
    )


def put(*path):
    """A change setting ``records[path[0]]...[path[-2]]`` to ``path[-1]``."""

    def change(records):
        target = records
        for key in path[:-2]:
            target = target[key]
        target[path[-2]] = path[-1]

    return change


def summary_row(name, key, value):
    """A change setting a summary row's 90% ``width`` or one of its ``truth`` fields."""

    def change(records):
        rows = records["posterior"]["summary"]["parameters"]
        entry = next(row for row in rows if row["name"] == name)
        if key == "width":
            entry["intervals"][0]["width_fraction_of_searched_range"] = value
        else:
            entry["truth"][key] = value

    return change


def no_scored_best(records):
    """The benchmark writer's shape of a best run with no score: score and breakdown null."""
    records["benchmark"]["best"].update(score=None, score_breakdown=None)


def residual(value):
    return put("benchmark", "best", "score_breakdown", "columns", 0, "residual", value)


def inert_total(value):
    return put("sensitivity", "statistics", 0, "columns", 0, "inputs", 1, "total", value)


def unchanged(records):
    pass


BOUNDARIES = [
    # (gate, clause path, a change that passes, a change that fails)
    ("recovery", ("implausibility",), unchanged, unchanged),
    ("recovery", ("containment", "a"), summary_row("a", "q", 0.949), summary_row("a", "q", 0.951)),
    ("recovery", ("containment", "b"), unchanged, summary_row("b", "q_first_half", 0.99)),
    ("recovery", ("containment", "c"), summary_row("c", "q", 0.051), summary_row("c", "q", 0.049)),
    ("recovery", ("width", "a"), summary_row("a", "width", 0.80), summary_row("a", "width", 0.81)),
    (
        "recovery",
        ("chi2_per_bin",),
        put("benchmark", "best", "score", 3.0),
        put("benchmark", "best", "score", 3.02),
    ),
    ("recovery", ("residual",), residual(3.0), residual(-3.1)),
    ("recovery", ("convergence",), unchanged, put("posterior", "convergence", "converged", False)),
    ("inert", ("total_index",), inert_total(0.0099), inert_total(0.0101)),
    ("inert", ("width",), summary_row("Inert", "width", 0.81), summary_row("Inert", "width", 0.80)),
    ("agreement", ("scores",), unchanged, put("benchmark", "agreement", "scores_agree", False)),
    (
        "agreement",
        ("parameters", "b"),
        put("benchmark", "agreement", "parameters", 0, "spread", 0.2),
        put("benchmark", "agreement", "parameters", 0, "spread", 0.21),
    ),
]
"""Per clause, the masked columns being two and the implausibility cut 3.0: a known-good change and
a known-bad one either side of the clause's threshold where it has one (the implausibility clause
is given the value just below the cut and the cut itself; the inert width, which must exceed 0.80,
is given 0.81 and 0.80; the scores clause, the benchmark's own judgement, its recorded flag). The
containment level is 0.90, so a truth is inside from q 0.05 to q 0.95; ``b``'s bad row places one
half of the chain outside, and ``c``, which is neither identifiable nor constrained, is judged all
the same."""


def clause_flags(result):
    """Every clause's ``(gate, name[, parameter])`` and pass flag."""
    for gate, judged_gate in result["gates"].items():
        for name, entry in judged_gate["clauses"].items():
            if name in plant.PER_PARAMETER.get(gate, ()):
                yield from (((gate, name, key), c["pass"]) for key, c in entry.items())
            else:
                yield (gate, name), entry["pass"]


class TestGates(unittest.TestCase):
    """Each clause's known-good and known-bad control on hand-built records: the known-bad one
    fails that clause and its gate only, and the verdict with it."""

    def test_each_clause_passes_its_known_good_control_and_fails_its_known_bad_one(self):
        cut = 3.0
        for gate, path, good, bad in BOUNDARIES:
            for change, second, passes in (
                (good, float(np.nextafter(cut, 0.0)), True),
                (bad, cut, False),
            ):
                with self.subTest(clause=(gate, *path), passes=passes):
                    records = fragments()
                    change(records)
                    if path != ("implausibility",):
                        second = 1.0
                    result = judged(records, second)
                    clause = result["gates"][gate]["clauses"]
                    for key in path:
                        clause = clause[key]
                    self.assertIs(clause["pass"], passes)
                    flags = {name: g["pass"] for name, g in result["gates"].items()}
                    self.assertEqual(flags, {**dict.fromkeys(flags, True), gate: passes})
                    failed = [where for where, flag in clause_flags(result) if not flag]
                    self.assertEqual(failed, [] if passes else [(gate, *path)])
                    self.assertEqual(result["verdict"], "PASS" if passes else "FAIL")

    def test_a_parameter_named_pass_whose_width_fails_fails_its_gate(self):
        records = fragments()
        rows = records["posterior"]["summary"]["parameters"]
        rows.insert(0, {**copy.deepcopy(rows[0]), "name": "pass"})
        summary_row("pass", "width", 0.81)(records)
        result = plant.score_gates(
            records["posterior"],
            records["benchmark"],
            records["sensitivity"],
            GATES,
            ["pass"],
            3.0,
            1.0,
        )
        self.assertFalse(result["gates"]["recovery"]["clauses"]["width"]["pass"]["pass"])
        self.assertEqual((result["gates"]["recovery"]["pass"], result["verdict"]), (False, "FAIL"))

    def test_a_null_benchmark_number_is_refused_naming_the_field(self):
        for change, field in (
            (no_scored_best, "best.score"),
            (residual(None), "best.score_breakdown.columns.0.residual"),
        ):
            with self.subTest(field=field):
                records = fragments()
                change(records)
                with self.assertRaises(PlantError) as caught:
                    judged(records)
                self.assertIn(f"--benchmark: {field}:", str(caught.exception))

    def test_containment_is_judged_at_the_rules_level_which_the_posterior_must_record(self):
        for level, q, passes in ((0.90, 0.96, False), (0.9974, 0.96, True), (0.68, 0.83, True)):
            with self.subTest(level=level, q=q):
                records = fragments()
                summary_row("c", "q", q)(records)
                gates = dataclasses.replace(GATES, containment_level=level)
                result = plant.recovery_gate(
                    records["posterior"], records["benchmark"], gates, ["a"], 3.0, 1.0
                )
                clause = result["clauses"]["containment"]["c"]
                self.assertEqual((clause["pass"], clause["level"]), (passes, level))
        records = fragments()
        gates = dataclasses.replace(GATES, containment_level=0.95)
        with self.assertRaises(PlantError) as caught:
            plant.recovery_gate(records["posterior"], records["benchmark"], gates, ["a"], 3.0, 1.0)
        self.assertIn("containment_level", str(caught.exception))

    def test_a_control_with_no_identifiable_parameter_is_refused(self):
        with self.assertRaises(PlantError) as caught:
            judged(fragments(), identifiable=[])
        self.assertIn("identifiable", str(caught.exception))

    def test_a_vacuous_agreement_is_not_tested_and_the_verdict_still_passes(self):
        def flagged(records):
            records["benchmark"]["agreement"]["vacuous"] = True
            records["benchmark"]["verdict"] = {"vacuous_reason": "null control agrees"}

        def unconstrained(records):
            records["benchmark"].update(constrained=[])
            records["benchmark"]["agreement"]["parameters"] = []

        for change, untested in ((unchanged, 0), (flagged, 1), (unconstrained, 1)):
            with self.subTest(change.__name__):
                records = fragments()
                change(records)
                result = judged(records)
                self.assertEqual(result["verdict"], "PASS")
                self.assertEqual(len(result["not_tested"]), untested)
                self.assertEqual(len(result["gates"]["agreement"]["not_tested"]), untested)
        records = fragments()
        flagged(records)
        self.assertIn("null control agrees", judged(records)["not_tested"][0])

    def test_a_posterior_that_records_no_estimator_is_refused(self):
        self.assertTrue(plant.convergence_clause({"converged": True, "estimator": "tau"})["pass"])
        with self.assertRaises(PlantError) as caught:
            plant.convergence_clause({"converged": True})
        self.assertIn("records no convergence estimator", str(caught.exception))


class TestExecutables(unittest.TestCase):
    def test_the_latest_verified_attempts_binary_is_told_from_the_lineage_value(self):
        record = {
            "key_fields": {"executable_sha256": "origin"},
            "attempts": [
                {"status": "verified", "executable_sha256": "earlier"},
                {"status": "verified", "executable_sha256": "rebuilt"},
                {"status": "failed", "executable_sha256": "later"},
            ],
        }
        self.assertEqual(plant._executables(record), ("rebuilt", "origin"))
        self.assertEqual(plant._executables({"attempts": []}), (None, None))

    def test_the_planted_runs_binary_is_matched_against_the_calibration_stores_lineage(self):
        made, other = "a" * 64, "b" * 64
        record = {"attempts": [{"status": "verified", "executable_sha256": made}]}
        store = tmp_path(self)
        for members, matches in (
            ((), None),  # no lineage and no run: nothing to compare with
            ((other, made), True),
            ((other,), False),
        ):
            with self.subTest(members=len(members)):
                if members:
                    roles = ["origin", *["adopted"] * (len(members) - 1)]
                    lineage = [{"role": r, "sha256": m} for r, m in zip(roles, members)]
                    write_lineage(store, Lineage(tuple(lineage)))
                found = plant.executable_match(record, store)
                self.assertEqual(found["calibration_executables"], list(members))
                self.assertIs(found["matches"], matches)


class TestGateRule(unittest.TestCase):
    def test_the_example_rules_gates_are_the_stated_values(self):
        self.assertEqual(GATES, plant.Gates(0.80, 1.5, 3.0, 0.01, 0.80, 0.90))

    def test_the_containment_level_is_optional_and_a_probability(self):
        raw = yaml.safe_load(EXAMPLE_RULE.read_text())["gates"]
        del raw["recovery"]["containment_level"]
        self.assertEqual(plant.parse_gates(raw).containment_level, 0.90)
        for level in (0, 1, 1.5):
            raw["recovery"]["containment_level"] = level
            with self.assertRaises(PlantError) as caught:
                plant.parse_gates(raw)
            self.assertIn("containment_level", str(caught.exception))

    def test_a_missing_or_unknown_gate_key_or_absent_gates_are_refused_naming_the_key(self):
        raw = yaml.safe_load(EXAMPLE_RULE.read_text())["gates"]
        missing = copy.deepcopy(raw)
        del missing["inert"]["total_index"]
        unknown = copy.deepcopy(raw)
        unknown["recovery"]["extra"] = 1
        negative = {**copy.deepcopy(raw), "width_bound": -0.1}
        absolute = {**raw, "agreement": {"score_margin": 2.0, "score_fraction": 0.05}}
        for gates, key in (
            (missing, "gates.inert.total_index"),
            (unknown, "gates.recovery.extra"),
            (absolute, "gates.agreement: unknown key"),
            (negative, "width_bound"),
            (None, "gates"),
        ):
            with self.subTest(key=key):
                with self.assertRaises(PlantError) as caught:
                    plant.parse_gates(gates)
                self.assertIn(key, str(caught.exception))


CONTROL_FIT = {
    "name": "control fit",
    "statistics": [
        {
            "name": "sfrd",
            "weight": 1,
            "sigma_disc": 0,
            "error_model": {"kind": "assumed", "sigma": 0.05, "label": "a tolerance"},
            "mask": {"snapshots": [63, 58, 48, 41, 37, 32, 27]},
        }
    ],
    "implausibility_cut": 3,
}
SEARCHED = ("SfrEfficiency", "StarFormingDiskFactor")
"""The control's searched parameters (the spec's others are held). On the fake Mimic's ``smooth``
mode the star formation rate density, the fitted statistic, rises smoothly with the first and does
not depend on the second, so the first is identifiable and the second, like the inert coordinate,
is not."""
SETTINGS = {
    "emulate": {"restarts": 0},
    "region": {"n": 256, "seed": 1},
    "posterior": {"ess": 50, "min_draws": 400, "max_steps": 20000},
    "sensitivity": {"n": 64, "draws": 2},
    "benchmark": {"size": 4, "generations": 2, "starts": 1, "polish_max_iterations": 2},
}
"""Each step's settings in the control, small enough for a test; the posterior's are its own
defaults' scale, so its convergence is a real one."""
UNCONVERGED = {**SETTINGS, "region": {"n": 256}, "posterior": {"max_steps": 60}}
"""The control's settings with a posterior that cannot converge, at another region seed."""
EMULATOR_LINE = re.compile(r"emulator ([0-9a-f]{64}) \(")


def files_under(*directories):
    """Every file under ``directories``, by path, with its bytes and modification time."""
    found = (path for directory in directories for path in sorted(directory.rglob("*")))
    return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in found if p.is_file()}


_SCORED: dict = {}
"""The fixture's attributes, built by the first :class:`ScoreCase` subclass and shared."""


class ScoreCase(unittest.TestCase):
    """A planted-truth control of two points by ``plant run`` on the fake Mimic's ``smooth`` mode,
    on 16 training runs: interrupted at P2's score, and run again. The refusals of ``plant score``
    use P1's outputs with a second region (another seed, no truth), the sensitivity analysis of a
    second emulator and P2's at its other SubSteps. It is built once per test process and shared
    by every subclass."""

    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(in_process_mimic())
        if not _SCORED:
            before = set(vars(cls))
            cls.build()
            _SCORED.update({k: v for k, v in vars(cls).items() if k not in before})
        for name, value in _SCORED.items():
            setattr(cls, name, value)

    @classmethod
    def build(cls):
        """Run the control, and make what its refusals are scored against, on ``cls``."""
        cls.base = process_tmp_path()
        store = cls.base / "store"
        raw = yaml.safe_load(MINI_STORE_SPEC.read_text())
        ranges = yaml.safe_load((REPO_ROOT / "models/sage16/parameter_ranges.yaml").read_text())
        held = [
            p["name"] for p in ranges["parameters"] if p["searched"] and p["name"] not in SEARCHED
        ]
        raw["store"], raw["parameters"]["overrides"] = str(store), [
            {"name": name, "searched": False} for name in held
        ]
        cls.real_spec, cls.real_fit = cls.base / "real-spec.yaml", cls.base / "real-fit.yaml"
        cls.real_spec.write_text(yaml.safe_dump(raw, sort_keys=False))
        cls.real_fit.write_text(yaml.safe_dump(CONTROL_FIT, sort_keys=False))
        cls.root = fake_mimic_root(
            cls.base, fake_calibration_mimic_script(), calibration_spec=cls.real_spec
        )
        (cls.root / FAKE_MIMIC_MODE).write_text("smooth")
        spec = load_calibration_spec(cls.real_spec, cls.root)
        cls.rule = cls.base / "rule.yaml"
        gates = yaml.safe_load(EXAMPLE_RULE.read_text())["gates"]
        rule = {**valid_rule(spec), "identifiable": ["SfrEfficiency"], "gates": gates}
        cls.rule.write_text(yaml.safe_dump(rule))
        rng = np.random.default_rng(3)
        write_proposed_design(spec, "train", [[*rng.random(2).tolist(), u] for u in rng.random(16)])
        cls.command("run", "--spec", str(cls.real_spec), "--set", "train", "--workers", "4")
        shutil.copytree(store, cls.base / "store-before")
        cls.points, cls.planted_store = cls.base / "points.json", cls.base / "planted"
        cls.control = cls.base / "control"
        watched = (cls.control, store / "emulators", store / "regions", store / "benchmarks")
        log = cls.root / FAKE_MIMIC_RUNS
        cls.unconverged = []  # twice: (status, standard error, runs launched, a benchmark made)
        for _ in range(2):
            runs = len(log.read_text().splitlines())
            status, _, err = cls.run_control(cls.control, settings=UNCONVERGED)
            made = len(log.read_text().splitlines()) - runs
            cls.unconverged.append((status, err, made, (store / "benchmarks").exists()))
        real_score = plant.score_command

        def stop_at_p2(*arguments):  # an interruption of the control before P2's score
            if arguments[9] == "P2":
                raise RuntimeError("interrupted")
            return real_score(*arguments)

        with mock.patch.object(plant, "score_command", stop_at_p2):
            with contextlib.suppress(RuntimeError):
                cls.run_control(cls.control)
        cls.interrupted = files_under(*watched)
        cls.runs = [len(log.read_text().splitlines())]
        cls.status, cls.stdout, cls.stderr = cls.run_control(cls.control)
        cls.runs.append(len(log.read_text().splitlines()))
        cls.resumed = files_under(*watched)
        cls.spec, cls.fit, cls.truth = (cls.control / "P1" / name for name in FILES)
        cls.out = cls.control / "P1" / plant.SCORE_JSON
        inputs = json.loads(cls.out.read_text())["inputs"]
        cls.region = Path(inputs["region"]["path"]).parent
        cls.benchmark = Path(inputs["benchmark"]["path"])
        cls.sensitivity = Path(inputs["sensitivity"]["path"])
        p2 = json.loads((cls.control / "P2" / plant.SCORE_JSON).read_text())
        cls.other_substeps = Path(p2["inputs"]["sensitivity"]["path"])
        cls.emulator = json.loads(cls.out.read_text())["emulator"]
        cls.other_emulator = cls.emulate("--seed", "1")
        cls.other_sensitivity = cls.analyse(cls.other_emulator)
        regions = set((store / "regions").iterdir())
        cls.command(
            "region",
            "--spec",
            str(cls.spec),
            "--fit",
            str(cls.fit),
            "--emulator",
            cls.emulator,
            "--n",
            "256",
            "--seed",
            "3",
            "--substeps",
            "10",
            "--posterior",
            "--max-steps",
            "60",
            # The control's judging settings, so the posterior agreement rule judges the two.
            "--ess",
            str(SETTINGS["posterior"]["ess"]),
            "--min-draws",
            str(SETTINGS["posterior"]["min_draws"]),
        )
        [cls.other_region] = set((store / "regions").iterdir()) - regions

    @classmethod
    def run_control(cls, out, fit=None, settings=SETTINGS, **options):
        """``plant run`` of the rule's points into ``out``: status, standard output and error."""
        out_text, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out_text), contextlib.redirect_stderr(err):
            status = plant.run_command(
                cls.real_spec,
                cls.root,
                fit or cls.real_fit,
                cls.rule,
                cls.points,
                7,
                cls.planted_store,
                out,
                ["train"],
                workers=4,
                settings=settings,
                **options,
            )
        return status, out_text.getvalue(), err.getvalue()

    @classmethod
    def command(cls, *arguments):
        status, out, err = invoke(cls.root, *arguments)
        assert status == 0, (arguments, out, err)
        return out

    @classmethod
    def emulate(cls, *extra):
        out = cls.command(
            "emulate", "--spec", str(cls.spec), "--train", "train", "--restarts", "0", *extra
        )
        return EMULATOR_LINE.search(out).group(1)

    @classmethod
    def analyse(cls, emulator, *extra):
        before = set((cls.base / "store" / "emulators" / emulator).glob("sensitivity-*.json"))
        cls.command(
            "sensitivity",
            "--spec",
            str(cls.spec),
            "--emulator",
            emulator,
            "--n",
            "64",
            "--draws",
            "2",
            *extra,
        )
        [path] = (
            set((cls.base / "store" / "emulators" / emulator).glob("sensitivity-*.json")) - before
        )
        return path

    @classmethod
    def score(cls, out, **changes):
        options = {
            "spec": cls.spec,
            "fit": cls.fit,
            "truth": cls.truth,
            "region": cls.region,
            "benchmark": cls.benchmark,
            "sensitivity": cls.sensitivity,
            "rule": cls.rule,
            "points": cls.points,
            "point": "P1",
            "out": out,
        }
        options.update(changes)
        arguments = [item for key, value in options.items() for item in (f"--{key}", str(value))]
        return invoke(cls.root, "plant", "score", *arguments)


def altered_inputs(change):
    """``plant.load_inputs`` with ``change`` applied to what it loads (a record's state that the
    fixture's own commands do not write)."""
    real = plant.load_inputs

    def load(*arguments, **options):
        inputs = real(*arguments, **options)
        change(inputs)
        return inputs

    return mock.patch.object(plant, "load_inputs", load)


def raw_field(record, key):
    """A record's field itself (a :class:`report_inputs.Record` hands out copies)."""
    return dict.__getitem__(record, key)


def judgeable():
    """The posterior agreement rule's setting floors lowered to the fixture's own settings (ESS
    target 50, 400 draws), so its posteriors (12 walkers, 6,000 retained steps, far below the
    bench's floors) are judged as written. The floors and the rule's statistics are tested on
    hand-built records and chains (test_posterior_agreement); this tests a command's use of it on
    real records and draws."""
    return mock.patch.dict(
        posterior_agreement_module.SETTING_FLOORS,
        {"ess_target": (50, "at least"), "min_draws": (400, "at least")},
    )


def sha256_of(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TestRunRequest(unittest.TestCase):
    """The request ``plant run`` binds ``--out`` to, and the options the command line gives it."""

    REQUEST = {"spec_sha256": "a" * 64, "train": ["train"], "validate": None}
    DEFAULTS = {"floor_empty": False, "min_finite_fraction": 0.95}

    def test_a_format_1_request_reads_as_the_default_training_options(self):
        out = tmp_path(self)
        document = {"format_version": 1, **self.REQUEST}
        (out / plant.REQUEST_JSON).write_text(json.dumps(document))
        plant.bind_request(out, {**self.REQUEST, **self.DEFAULTS})
        with self.assertRaisesRegex(PlantError, "floor_empty"):
            plant.bind_request(out, {**self.REQUEST, **self.DEFAULTS, "floor_empty": True})

    def test_a_request_of_another_format_is_refused(self):
        out = tmp_path(self)
        (out / plant.REQUEST_JSON).write_text(json.dumps({"format_version": 3, **self.REQUEST}))
        with self.assertRaisesRegex(PlantError, "format 3"):
            plant.bind_request(out, {**self.REQUEST, **self.DEFAULTS})

    def test_the_command_line_gives_the_training_options_to_the_control(self):
        base = ["plant", "run", "--spec", "s.yaml", "--fit", "f.yaml", "--rule", "r.yaml"]
        base += ["--points", "p.json", "--planted-store", "ps", "--out", "o", "--train", "a"]
        given = ["--floor-empty", "--min-finite-fraction", "0.5"]
        for extra, expected in (([], (False, 0.95)), (given, (True, 0.5))):
            with self.subTest(extra=extra):
                with mock.patch.object(cli, "plant_run_command", return_value=0) as called:
                    status, err = run(base + extra)
                self.assertEqual(status, 0, err)
                options = called.call_args.kwargs
                self.assertEqual((options["floor_empty"], options["min_finite_fraction"]), expected)


class TestRun(ScoreCase):
    """``plant run``: the known-good control passes every point, the same control with its
    emulator sabotaged fails, and a control interrupted near its end goes on without redoing
    anything."""

    CLAUSES = {
        "recovery": {
            "implausibility",
            "width",
            "containment",
            "convergence",
            "chi2_per_bin",
            "residual",
        },
        "inert": {"total_index", "width"},
        "agreement": {"scores", "parameters"},
    }

    def test_the_control_passes_every_point_with_every_clause_judged_and_passing(self):
        self.assertEqual(self.status, 0, self.stderr)
        scores = [self.control / point / plant.SCORE_JSON for point in ("P1", "P2")]
        rows = [
            {"point": f"P{n}", "verdict": "PASS", "score": f"P{n}/plant-score.json"}
            | {"sha256": sha256_of(path)}
            for n, path in enumerate(scores, 1)
        ]
        self.assertEqual(
            json.loads((self.control / plant.RUN_JSON).read_text()),
            {"format_version": 1, "verdict": "PASS", "points": rows},
        )
        for path in scores:
            document = json.loads(path.read_text())
            gates = document["gates"]
            self.assertEqual({name: set(g["clauses"]) for name, g in gates.items()}, self.CLAUSES)
            judged_parameters = [
                list(gates["recovery"]["clauses"]["containment"]),
                list(gates["agreement"]["clauses"]["parameters"]),
            ]
            self.assertEqual(judged_parameters, [list(SEARCHED), ["SfrEfficiency"]])
            self.assertEqual([where for where, flag in clause_flags(document) if not flag], [])
            self.assertEqual((document["verdict"], document["not_tested"]), ("PASS", []))
        build = yaml.safe_load((self.control / "P1" / "planted-run.yaml").read_text())
        self.assertIs(build["matches"], True)

    def test_an_unconverged_posterior_stops_the_control_before_its_benchmark_every_time(self):
        # The fixture's first two calls, before the control above (another region seed, a larger
        # step limit) went on: the first launched P1's planted run only, the second nothing.
        stopped = [(status, made, benchmarked) for status, _, made, benchmarked in self.unconverged]
        self.assertEqual(stopped, [(2, 1, False), (2, 0, False)])
        self.assertIn("P1", self.unconverged[0][1])
        self.assertIn("--independent-region", self.unconverged[0][1])

    def test_the_training_options_reach_the_planted_emulator_and_bind_the_out(self):
        """``floor_empty`` and ``min_finite_fraction`` go to ``emulate``'s training of the planted
        emulator (its defaults when absent) and are part of the request ``--out`` belongs to."""
        cases = {
            "defaults": ({}, False, 0.95),
            "floor_empty": ({"floor_empty": True}, True, 0.95),
            "min_finite_fraction": ({"min_finite_fraction": 0.9}, False, 0.9),
        }
        for name, (options, floor_empty, fraction) in cases.items():
            with self.subTest(name):
                out, trained = tmp_path(self) / name, []

                def stop_at_emulate(*arguments, trained=trained, **settings):
                    trained.append(settings)
                    return EmulateResult(2, None)

                with mock.patch.object(plant, "emulate_command", stop_at_emulate):
                    status, _, err = self.run_control(out, **options)
                self.assertEqual(status, 2, err)
                self.assertEqual(
                    [(s["floor_empty"], s["min_finite_fraction"]) for s in trained],
                    [(floor_empty, fraction)],
                )
                request = json.loads((out / plant.REQUEST_JSON).read_text())
                self.assertEqual(request["floor_empty"], floor_empty)
                self.assertEqual(request["min_finite_fraction"], fraction)
                if options:
                    with self.assertRaisesRegex(PlantError, next(iter(options))):
                        self.run_control(out)

    def test_a_resumed_control_reads_only_the_current_score_formats(self):
        """A finished control copied and run again skips its scored points: with P1's score
        stamped format 2 (an agreement judged by one absolute tolerance) the run is refused,
        naming the file and the remedy; with it a format-3 score whose stored verdict is ``not
        tested``, the control's verdict is ``not tested``, never PASS."""
        out = tmp_path(self) / "control"
        shutil.copytree(self.control, out)
        score = out / "P1" / plant.SCORE_JSON
        document = json.loads(score.read_text())
        score.write_text(json.dumps({**document, "format_version": 2}))
        with self.assertRaises(PlantError) as caught:
            self.run_control(out)
        self.assertIn(f"{score}: a plant score of format 2, not 1 or 3", str(caught.exception))
        self.assertIn("score P1 again with plant score", str(caught.exception))
        untested = {**document, "format_version": 3, "verdict": "not tested"}
        score.write_text(json.dumps({**untested, "not_tested": ["recovery: as stamped"]}))
        status, printed, err = self.run_control(out)
        self.assertEqual(status, 0, err)
        self.assertEqual(json.loads((out / plant.RUN_JSON).read_text())["verdict"], "not tested")
        self.assertIn("plant run: not tested over 2 point(s)", printed)

    def test_a_control_interrupted_at_its_last_score_goes_on_without_redoing_a_step(self):
        self.assertEqual(self.runs[0], self.runs[1])  # the second call launched no Mimic run
        kept = {path: self.resumed.get(path) for path in self.interrupted}
        self.assertEqual(kept, self.interrupted)  # the same bytes, never rewritten
        self.assertEqual(
            set(self.resumed) - set(self.interrupted),
            {self.control / "P2" / plant.SCORE_JSON, self.control / plant.RUN_JSON},
        )

    def control_refusal(self, rule, points, out, settings=SETTINGS):
        """The error ``plant run`` raises for this request, with the Mimic runs it launched and
        whether it wrote under ``out`` or the planted store."""
        log, watched = self.root / FAKE_MIMIC_RUNS, (out, self.planted_store)
        runs, before = len(log.read_text().splitlines()), files_under(*watched)
        with self.assertRaises((PlantError, PosteriorError)) as caught:
            plant.run_command(
                self.real_spec,
                self.root,
                self.real_fit,
                rule,
                points,
                None,
                self.planted_store,
                out,
                ["train"],
                settings=settings,
            )
        changed = files_under(*watched) != before
        return caught.exception, len(log.read_text().splitlines()) - runs, changed

    def test_a_finished_control_is_refused_another_points_file_and_writes_nothing(self):
        other = tmp_path(self) / "points.json"
        with contextlib.redirect_stdout(io.StringIO()):
            plant.points_command(self.real_spec, self.root, self.rule, 8, other)
        error, runs, changed = self.control_refusal(self.rule, other, self.control)
        self.assertEqual((type(error), runs, changed), (PlantError, 0, False))
        self.assertIn("--out", str(error))
        self.assertIn("points_sha256", str(error))

    def test_what_the_score_or_the_region_would_refuse_is_refused_before_any_run(self):
        rule = yaml.safe_load(self.rule.read_text())
        level = copy.deepcopy(rule)
        level["gates"]["recovery"]["containment_level"] = 0.95  # not a level the posterior records
        posterior = {**SETTINGS, "posterior": {"max_steps": 1}}  # keeps 1 step after burn-in
        for changed, settings, error, named in (
            ({**rule, "identifiable": []}, SETTINGS, PlantError, "identifiable"),
            (level, SETTINGS, PlantError, "containment_level"),
            (rule, posterior, PosteriorError, "--max-steps"),
        ):
            with self.subTest(named=named):
                path, out = tmp_path(self) / "rule.yaml", tmp_path(self) / "control"
                path.write_text(yaml.safe_dump(changed))
                found, runs, _ = self.control_refusal(path, self.points, out, settings)
                self.assertEqual((type(found), runs, out.exists()), (error, 0, False))
                self.assertIn(named, str(found))

    def other_store(self):
        """A copy of the calibration store before the control, named by the store variable."""
        store = tmp_path(self) / "store"
        shutil.copytree(self.base / "store-before", store)
        return mock.patch.dict(os.environ, {STORE_ENV: str(store)})

    def test_a_fit_with_a_validation_criterion_is_stopped_by_a_failed_validation(self):
        fit = tmp_path(self) / "fit.yaml"
        criterion = {"coverage_min": 0.9, "false_exclusion_max": 0.1, "sharpness_max": 2.0}
        fit.write_text(yaml.safe_dump({**CONTROL_FIT, "validation": {**criterion, "min_runs": 3}}))
        out = tmp_path(self) / "control"
        with self.other_store():
            spec = load_calibration_spec(self.real_spec, self.root)
            write_proposed_design(spec, "held", [[0.5, 0.5, 0.5], [0.2, 0.7, 0.1], [0.8, 0.3, 0.9]])
            self.command("run", "--spec", str(self.real_spec), "--set", "held", "--workers", "3")
            status, _, err = invoke(
                self.root,
                "plant",
                "run",
                "--spec",
                str(self.real_spec),
                "--fit",
                str(fit),
                "--rule",
                str(self.rule),
                "--points",
                str(self.points),
                "--planted-store",
                str(self.planted_store),
                "--out",
                str(out),
                "--train",
                "train",
            )
            self.assertEqual((status, "--validate" in err, out.exists()), (1, True, False))
            with self.assertRaises(ValidationError):  # 21 pairs: the group clauses fail
                self.run_control(out, fit, validate="held")
            planted_spec = load_calibration_spec(out / "P1" / "spec.yaml", self.root)
            planted = load_fit_definition(out / "P1" / "fit.yaml", planted_spec)
            emulator = (out / plant.EMULATOR_TXT).read_text().strip()
            record = validation_path(spec.store, emulator, "held", planted.identity)
            self.assertEqual(json.loads(record.read_text())["verdict"]["status"], "fail")
            self.assertFalse((spec.store / "regions").exists())

    def test_the_control_fails_when_the_regions_emulator_is_sabotaged(self):
        real = region_module.load_emulator

        def raised(at, identity):  # the mean raised by 0.15 dex, three of the fit's sigmas
            emulator = real(at, identity)
            models = tuple(dataclasses.replace(m, y_mean=m.y_mean + 0.15) for m in emulator.models)
            return dataclasses.replace(emulator, models=models)

        out = tmp_path(self) / "control"
        with self.other_store():
            with mock.patch.object(region_module, "load_emulator", raised):
                status, _, err = self.run_control(out)
        self.assertEqual(status, 0, err)
        self.assertEqual(json.loads((out / plant.RUN_JSON).read_text())["verdict"], "FAIL")
        for point in ("P1", "P2"):
            document = json.loads((out / point / plant.SCORE_JSON).read_text())
            failed = [where for where, flag in clause_flags(document) if not flag]
            self.assertEqual(failed, [("recovery", "containment", "SfrEfficiency")], point)

    def test_a_truth_planted_at_other_substeps_is_refused_before_the_region_is_computed(self):
        values = yaml.safe_load(self.truth.read_text())
        self.assertEqual(values[TRUTH_SUBSTEPS], 10)  # P1's numerics
        malformed = tmp_path(self) / "truth.yaml"
        malformed.write_text(yaml.safe_dump({**values, TRUTH_SUBSTEPS: "ten"}))
        regions = sorted((self.base / "store" / "regions").iterdir())
        for truth, substeps, named in ((self.truth, "20", "--truth"), (malformed, "10", "ten")):
            with self.subTest(named=named):
                status, _, err = invoke(
                    self.root,
                    "region",
                    "--spec",
                    str(self.spec),
                    "--fit",
                    str(self.fit),
                    "--emulator",
                    self.emulator,
                    "--n",
                    "256",
                    "--seed",
                    "2",
                    "--substeps",
                    substeps,
                    "--posterior",
                    "--truth",
                    str(truth),
                )
                self.assertEqual(status, 1, err)
                self.assertIn(named, err)
        self.assertEqual(sorted((self.base / "store" / "regions").iterdir()), regions)


class TestScore(ScoreCase):
    """The wiring of ``plant score``: what the document records of its inputs."""

    def setUp(self):
        self.assertEqual(self.status, 0, self.stderr)
        self.document = json.loads(self.out.read_text())

    def test_the_document_records_its_inputs_executables_and_the_stored_flags(self):
        inputs = self.document["inputs"]
        files = {
            "spec": self.spec,
            "fit": self.fit,
            "truth": self.truth,
            "rule": self.rule,
            "points": self.points,
            "region": self.region / "region.json",
            "posterior": self.region / "posterior.json",
            "benchmark": self.benchmark,
            "sensitivity": self.sensitivity,
        }
        run = self.document["planted_run"]
        files["planted_run"] = Path(run["store"]) / "runs" / run["key"] / "record.json"
        for tag, path in files.items():
            self.assertEqual(inputs[tag]["sha256"], sha256_of(path), tag)
        record = json.loads(files["planted_run"].read_text())
        executable = record["key_fields"]["executable_sha256"]
        self.assertEqual(
            self.document["executables"],
            {
                "planted_run": {"attempt": executable, "lineage": executable},
                "emulator_training": {"attempts": [executable], "lineage": [executable]},
            },
        )
        region = json.loads((self.region / "region.json").read_text())
        benchmark = json.loads(self.benchmark.read_text())
        self.assertEqual(
            self.document["validation"],
            {"region": region["validation"], "benchmark": benchmark["validation"]},
        )
        flags = {key: benchmark["agreement"][key] for key in ("scores_agree", "vacuous")}
        self.assertEqual(self.document["benchmark_flags"], flags)
        posterior = json.loads((self.region / "posterior.json").read_text())
        convergence = self.document["gates"]["recovery"]["clauses"]["convergence"]
        converged = posterior["convergence"]["converged"]
        self.assertEqual(self.document["point"], "P1")
        searched = [p.name for p in load_calibration_spec(self.spec, self.root).parameters.searched]
        containment = self.document["gates"]["recovery"]["clauses"]["containment"]
        self.assertEqual(list(containment), searched)  # every searched parameter, none else
        for clause in containment.values():
            self.assertEqual(clause["level"], 0.90)
            self.assertAlmostEqual(clause["bounds"][0], 0.05)
            self.assertAlmostEqual(clause["bounds"][1], 0.95)
        self.assertEqual(convergence["pass"], converged)

    def implausibility_at(self, posterior, inert):
        """``region.implausibility`` at the posterior's recorded truth units, the region's
        conditioned inputs and the inert unit ``inert`` (the region's when None)."""
        spec = load_calibration_spec(self.spec, self.root)
        fit = load_fit_definition(self.fit, spec)
        region = json.loads((self.region / "region.json").read_text())
        rows = posterior["summary"]["parameters"]
        conditioned = dict(region["conditioned"])
        if inert is not None:
            conditioned[posterior["inert"]["input"]] = inert
        with StoreLock(spec.store):
            emulator = load_emulator(spec.store, region["emulator"])
            training = emulator_training(spec, spec.store, emulator)
        units = [[row["truth"]["unit"] for row in rows if not row["inert"]]]
        judged = implausibility(emulator, training, fit, emulator.full_inputs(units, conditioned))
        return float(judged.second[0]), float(judged.largest[0])

    def test_the_implausibility_is_the_regions_at_the_recorded_truth(self):
        posterior = json.loads((self.region / "posterior.json").read_text())
        inert = next(row for row in posterior["summary"]["parameters"] if row["inert"])
        clause = self.document["gates"]["recovery"]["clauses"]["implausibility"]
        expected = self.implausibility_at(posterior, inert["truth"]["unit"])
        self.assertEqual((clause["value"], clause["largest"]), expected)

    def test_a_truth_without_the_inert_value_or_substeps_is_judged_at_the_regions_inert(self):
        values = yaml.safe_load(self.truth.read_text())
        del values["InertControl"], values[TRUTH_SUBSTEPS]
        other = tmp_path(self) / "truth.yaml"
        other.write_text(yaml.safe_dump(values))

        def recorded_as_other(inputs):
            raw_field(inputs.posterior, "truth")["sha256"] = sha256_of(other)

        out = tmp_path(self) / "score.json"
        with altered_inputs(recorded_as_other):
            status, _, err = self.score(out, truth=other)
        self.assertEqual(status, 0, err)
        clause = json.loads(out.read_text())["gates"]["recovery"]["clauses"]["implausibility"]
        posterior = json.loads((self.region / "posterior.json").read_text())
        self.assertEqual(
            (clause["value"], clause["largest"]), self.implausibility_at(posterior, None)
        )

    def test_a_pass_with_something_not_tested_is_printed_as_plant_run_states_it(self):
        def vacuous(inputs):
            raw_field(inputs.benchmark, "agreement")["vacuous"] = True

        out = tmp_path(self) / "score.json"
        with altered_inputs(vacuous):
            status, printed, err = self.score(out)
        self.assertEqual(status, 0, err)
        document = json.loads(out.read_text())
        self.assertEqual((document["verdict"], len(document["not_tested"])), ("PASS", 1))
        self.assertTrue(printed.startswith(f"plant score: {plant.NOT_TESTED} ("), printed)

    def test_the_planted_runs_binary_is_recorded_beside_its_lineage_value(self):
        run = self.document["planted_run"]
        path = Path(run["store"]) / "runs" / run["key"] / "record.json"
        original = path.read_bytes()
        self.addCleanup(path.write_bytes, original)
        record = json.loads(original)
        record["attempts"][-1]["executable_sha256"] = "b" * 64
        path.write_text(json.dumps(record))
        out = tmp_path(self) / "score.json"
        status, _, err = self.score(out)
        self.assertEqual(status, 0, err)
        lineage = record["key_fields"]["executable_sha256"]
        self.assertEqual(
            json.loads(out.read_text())["executables"]["planted_run"],
            {"attempt": "b" * 64, "lineage": lineage},
        )


class TestScoreRefusals(ScoreCase):
    """Each refusal exits 1, names its input and writes nothing."""

    def refused(self, named, change=None, **options):
        out = options.pop("out", None) or tmp_path(self) / "score.json"
        before = out.read_bytes() if out.exists() else None
        with altered_inputs(change) if change else contextlib.nullcontext():
            status, _, err = self.score(out, **options)
        self.assertEqual(status, 1, err)
        self.assertIn(named, err)
        self.assertEqual(out.read_bytes() if out.exists() else None, before)
        return err

    def test_a_posterior_without_a_truth_is_refused(self):
        def drop(inputs):
            dict.__setitem__(inputs.posterior, "truth", None)  # as region without --truth writes

        self.refused("--region", drop)

    def test_a_truth_file_of_another_sha256_is_refused(self):
        values = yaml.safe_load(self.truth.read_text())
        values["InertControl"] *= 1.5
        other = tmp_path(self) / "truth.yaml"
        other.write_text(yaml.safe_dump(values))
        self.refused("--truth", truth=other)

    def test_a_benchmark_of_another_region_is_refused(self):
        self.refused("region SHA-256", region=self.other_region)

    def test_a_sensitivity_analysis_of_another_emulator_is_refused(self):
        err = self.refused("emulator", sensitivity=self.other_sensitivity)
        self.assertIn(self.emulator, err)
        self.assertIn(self.other_emulator, err)

    def test_a_region_and_sensitivity_analysis_at_other_substeps_are_refused(self):
        self.refused("SubSteps", sensitivity=self.other_substeps)

    def test_a_planted_run_whose_parameters_are_not_the_truths_is_refused(self):
        values = yaml.safe_load(self.truth.read_text())
        values["SfrEfficiency"] *= 1.01
        other = tmp_path(self) / "truth.yaml"
        other.write_text(yaml.safe_dump(values))

        def recorded_as_other(inputs):
            raw_field(inputs.posterior, "truth")["sha256"] = sha256_of(other)

        err = self.refused("--truth", recorded_as_other, truth=other)
        self.assertIn("['SfrEfficiency']", err)

    def test_a_fitted_statistic_whose_target_is_not_a_model_run_is_refused(self):
        spec = load_calibration_spec(self.real_spec, self.root)
        with self.assertRaises(PlantError) as caught:
            plant._planted_run(spec, load_fit_definition(self.real_fit, spec))
        self.assertIn("--fit: statistic 'sfrd'", str(caught.exception))

    def test_an_out_in_another_spelling_of_the_planted_runs_store_is_refused(self):
        store = Path(json.loads(self.out.read_text())["planted_run"]["store"])
        spelled = store.with_name(store.name.upper())
        if not spelled.exists():
            self.skipTest("the test volume is case-sensitive: no other spelling of the store")
        before = sorted(store.rglob("*"))
        self.refused("--out", out=spelled / "score.json")
        self.assertEqual(sorted(store.rglob("*")), before)

    def test_a_planted_fit_with_a_non_zero_sigma_disc_is_refused(self):
        def widen(inputs):
            [statistic] = inputs.fit.statistics
            changed = dataclasses.replace(statistic, sigma_disc=0.1)
            inputs.fit = dataclasses.replace(inputs.fit, statistics=(changed,))

        self.refused("--fit", widen)

    def test_an_existing_out_is_refused_and_left_alone(self):
        out = tmp_path(self) / "score.json"
        out.write_bytes(b"kept")
        self.refused(str(out), out=out)

    def test_another_point_of_the_file_than_the_planted_one_is_refused(self):
        self.refused("--point", point="P2")

    def test_a_rule_that_did_not_draw_the_points_is_refused(self):
        rule = yaml.safe_load(self.rule.read_text())
        rule["gates"]["width_bound"] = 0.99  # loosened after the points were drawn
        other = tmp_path(self) / "rule.yaml"
        other.write_text(yaml.safe_dump(rule))
        self.refused("--rule", rule=other)

    def test_a_rule_with_a_missing_gate_key_is_refused(self):
        rule = yaml.safe_load(self.rule.read_text())
        del rule["gates"]["inert"]["total_index"]
        other = tmp_path(self) / "rule.yaml"
        other.write_text(yaml.safe_dump(rule))
        self.refused("gates.inert.total_index", rule=other)


def twin_region(source, target, seed, change=None):
    """A copy of region directory ``source`` at ``target`` recorded as computed at region seed
    ``seed`` and, as ``plant run`` samples it, posterior seed ``seed``: ``region.json``'s
    ``settings.seed``, and ``posterior.json``'s ``region_settings.seed``, ``region.sha256`` and
    ``settings.posterior_seed``, rewritten; ``change``, when given, alters the
    posterior document further before it is written. The draws are ``source``'s, byte for byte."""
    shutil.copytree(source, target)
    region = json.loads((target / "region.json").read_text())
    region["settings"]["seed"] = seed
    data = (json.dumps(region, indent=2) + "\n").encode("utf-8")
    (target / "region.json").write_bytes(data)
    posterior = json.loads((target / "posterior.json").read_text())
    posterior["region"]["sha256"] = hashlib.sha256(data).hexdigest()
    posterior["region_settings"]["seed"] = seed
    posterior["settings"]["posterior_seed"] = seed
    if change is not None:
        change(posterior)
    (target / "posterior.json").write_text(json.dumps(posterior, indent=2) + "\n")
    return target


def short_of_chain_length(posterior):
    """Record a posterior as short only of chain length in its first coordinate: its chain 30 tau
    long, and what follows from that as the sampler computes it (its ``tau``, its ESS, walkers
    times 30, and the settling against the largest ``tau``)."""
    convergence = posterior["convergence"]
    entry = convergence["parameters"][0]
    retained, walkers = convergence["retained_steps"], posterior["settings"]["walkers"]
    entry.update(chain_taus=30.0, tau=retained / 30.0, ess=walkers * 30.0)
    settled = convergence["settled"]
    largest = max(parameter["tau"] for parameter in convergence["parameters"])
    settled["taus"] = (convergence["burn_in_steps"] - settled["last_change_step"]) / largest
    settled["met"] = settled["taus"] >= settled["required_taus"]
    posterior["convergence"]["converged"] = False
    posterior["convergence"]["shortfall"] = [
        {
            "name": entry["name"],
            "reason": "chain length 30 tau, below 50 tau",
            "kinds": ["chain_length"],
        }
    ]


class TestScoreWithAnIndependentRegion(ScoreCase):
    """``plant score --independent-region``: the recovery gate's convergence clause is the posterior
    agreement rule on the two posteriors, and without the option the format-1 score uses the primary
    posterior's recorded convergence flag. The independent regions are copies of P1's (its draws, so
    the quantiles agree exactly) recorded at other region seeds, one of them short of chain length;
    P1's second region (seed 3, 60 steps) is a real unconverged posterior."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        twins = class_tmp_path(cls)
        cls.twin = twin_region(cls.region, twins / "seed-5", 5)
        cls.short = twin_region(cls.region, twins / "seed-6", 6, short_of_chain_length)

        def other_emulator(posterior):
            posterior["emulator"] = "f" * 64

        def other_n(posterior):
            posterior["region_settings"]["n"] = 512

        cls.other_emulator_twin = twin_region(cls.region, twins / "seed-7", 7, other_emulator)
        cls.other_n_twin = twin_region(cls.region, twins / "seed-8", 8, other_n)

        def format_3_without_resets(posterior):
            posterior["format_version"] = 3
            del posterior["convergence"]["settled"], posterior["convergence"]["resets"]

        cls.unsettleable = twin_region(cls.region, twins / "seed-9", 9, format_3_without_resets)

    def scored(self, independent, resolution_errors=1e-9):
        """The score against ``independent``, under the fixture's setting floors
        (:func:`judgeable`) and with the resolution made fine (``RESOLUTION_ERRORS`` 10^-9, so the
        fixture's short chains resolve the tolerance where their indicators' windows are found)
        unless ``resolution_errors`` says otherwise."""
        out = tmp_path(self) / "score.json"
        with judgeable(), mock.patch.object(
            posterior_agreement_module, "RESOLUTION_ERRORS", resolution_errors
        ):
            status, printed, err = self.score(out, **{"independent-region": independent})
        self.assertEqual(status, 0, err)
        return json.loads(out.read_text()), printed

    def test_known_good_without_the_option_the_score_is_format_1_with_the_recorded_flag(self):
        out = tmp_path(self) / "score.json"
        status, printed, err = self.score(out)
        self.assertEqual(status, 0, err)
        self.assertEqual(out.read_bytes(), self.out.read_bytes())  # plant run's own score
        document = json.loads(out.read_text())
        self.assertEqual(document["format_version"], 1)
        self.assertEqual(
            set(document["inputs"]),
            {
                "spec",
                "template",
                "ranges",
                "fit",
                "region",
                "region.npz",
                "posterior",
                "draws",
                "benchmark",
                "sensitivity",
                "truth",
                "rule",
                "points",
                "planted_run",
            },
        )
        clause = document["gates"]["recovery"]["clauses"]["convergence"]
        self.assertEqual(clause, {"value": True, "threshold": True, "pass": True})
        self.assertNotIn("posterior agreement", printed)

    def test_known_good_an_agreeing_converged_independent_posterior_passes_in_converged_mode(self):
        """The independent region holds P1's own draws, so every searched coordinate agrees: the
        convergence clause is the rules met (value, threshold and flag alike), each searched
        coordinate's agreement clause ``agree`` against ``agree``, and the score format 3."""
        document, printed = self.scored(self.twin)
        self.assertEqual(document["format_version"], 3)
        clauses = document["gates"]["recovery"]["clauses"]
        convergence = clauses["convergence"]
        self.assertEqual(
            (convergence["value"], convergence["threshold"], convergence["pass"]),
            (True, True, True),
        )
        self.assertEqual(
            (convergence["mode"], convergence["unmet"]),
            ("converged", {"primary": [], "independent": []}),
        )
        searched = json.loads((self.region / "posterior.json").read_text())["searched"]
        self.assertEqual(list(clauses["agreement"]), searched)
        for clause in clauses["agreement"].values():
            self.assertEqual(
                (clause["value"], clause["threshold"], clause["pass"], clause["largest_delta"]),
                ("agree", "agree", True, 0.0),
            )
        record = convergence["posterior_agreement"]
        self.assertEqual(record["posteriors"]["independent"]["region_seed"], 5)
        self.assertEqual(record["posteriors"]["primary"]["region_seed"], 1)
        for tag, name in (
            ("region", "region.json"),
            ("region.npz", "region.npz"),
            ("posterior", "posterior.json"),
            ("draws", "posterior-draws.npz"),
        ):
            entry = document["inputs"][f"independent_{tag}"]
            self.assertEqual(
                (Path(entry["path"]), entry["sha256"]),
                (self.twin / name, sha256_of(self.twin / name)),
            )
        self.assertEqual(document["verdict"], "PASS")
        self.assertIn("; convergence by posterior agreement: PASS (mode converged;", printed)

    def test_known_good_an_independent_posterior_short_of_chain_length_alone_passes(self):
        document, _ = self.scored(self.short)
        clause = document["gates"]["recovery"]["clauses"]["convergence"]
        self.assertEqual((clause["pass"], clause["mode"]), (True, "agreement"))
        independent = clause["posterior_agreement"]["posteriors"]["independent"]
        self.assertEqual(
            (independent["converged"], independent["unmet"], independent["shortfall"][0]["kinds"]),
            (False, [], ["chain_length"]),
        )

    def test_an_unresolved_coordinate_is_not_tested_never_passed(self):
        """With the resolution made coarse (``RESOLUTION_ERRORS`` 10^9) no quantile is resolved:
        each agreement clause is ``not tested`` (its flag false, against ``agree``) and judges
        nothing, the rules still pass the convergence clause, the recovery gate names each
        coordinate as not tested, and the score prints not tested, never PASS."""
        document, printed = self.scored(self.twin, resolution_errors=1e9)
        self.assertEqual(document["verdict"], "not tested")  # stored as printed
        recovery = document["gates"]["recovery"]
        for clause in recovery["clauses"]["agreement"].values():
            self.assertEqual(
                (clause["value"], clause["threshold"], clause["pass"]),
                ("not tested", "agree", False),
            )
        self.assertTrue(recovery["clauses"]["convergence"]["pass"])
        self.assertEqual(len(recovery["not_tested"]), len(recovery["clauses"]["agreement"]))
        self.assertTrue(printed.startswith(f"plant score: {plant.NOT_TESTED} ("), printed)
        self.assertIn("convergence by posterior agreement: not tested (", printed)

    def test_a_record_that_cannot_show_its_settling_is_not_tested_never_failed(self):
        """An independent posterior of format 3 recorded without its resets: its settling cannot be
        judged and nothing is unmet, so the convergence clause is not tested (judging nothing, its
        reason named in the gate's ``not_tested``) and the score is not tested, as
        ``posterior-agree`` says, never FAIL."""
        document, _ = self.scored(self.unsettleable)
        recovery = document["gates"]["recovery"]
        clause = recovery["clauses"]["convergence"]
        reason = "the settling cannot be judged from the record"
        self.assertEqual((clause["value"], clause["pass"]), ("not tested", False))
        self.assertEqual(clause["unjudged"], {"primary": [], "independent": [reason]})
        self.assertIn(
            f"the posterior agreement cannot judge the independent posterior: {reason}",
            recovery["not_tested"],
        )
        self.assertEqual((recovery["pass"], document["verdict"]), (True, "not tested"))

    def test_the_agreement_text_follows_the_not_tested_text_on_the_printed_line(self):
        def vacuous(inputs):
            if inputs.benchmark is not None:  # the primary's inputs: the independent has none
                raw_field(inputs.benchmark, "agreement")["vacuous"] = True

        out = tmp_path(self) / "score.json"
        with judgeable(), altered_inputs(vacuous), mock.patch.object(
            posterior_agreement_module, "RESOLUTION_ERRORS", 1e-9
        ):
            status, printed, err = self.score(out, **{"independent-region": self.twin})
        self.assertEqual(status, 0, err)
        document = json.loads(out.read_text())
        self.assertEqual((document["verdict"], len(document["not_tested"])), ("not tested", 1))
        self.assertTrue(printed.startswith(f"plant score: {plant.NOT_TESTED} ("), printed)
        self.assertLess(
            printed.index("; not tested: "),
            printed.index("; convergence by posterior agreement: PASS (mode converged;"),
        )

    def test_known_bad_an_unconverged_independent_posterior_fails_the_recovery_gate(self):
        document, printed = self.scored(self.other_region)
        clause = document["gates"]["recovery"]["clauses"]["convergence"]
        self.assertEqual((clause["value"], clause["pass"]), (False, False))
        self.assertEqual(clause["unmet"]["primary"], [])
        self.assertTrue(clause["unmet"]["independent"])
        record = clause["posterior_agreement"]
        self.assertGreater(
            max(abs(q["delta"]) for c in record["coordinates"] for q in c["quantiles"]), 0
        )  # its own draws are compared
        self.assertEqual(
            (document["gates"]["recovery"]["pass"], document["verdict"]), (False, "FAIL")
        )
        self.assertTrue(printed.startswith("plant score: FAIL ("), printed)

    def test_known_bad_an_independent_posterior_of_another_calibration_or_seed_is_refused(self):
        for independent, named in (
            (self.region, "region_settings.seed"),
            (self.other_emulator_twin, "emulator"),
            (self.other_n_twin, "region_settings.n"),
        ):
            with self.subTest(named=named):
                out = tmp_path(self) / "score.json"
                with judgeable():
                    status, _, err = self.score(out, **{"independent-region": independent})
                self.assertEqual(status, 1, err)
                self.assertIn(f"{independent / 'posterior.json'}: {named} ", err)
                self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
