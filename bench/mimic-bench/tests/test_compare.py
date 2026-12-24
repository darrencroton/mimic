"""``compare`` (:mod:`mimic_bench.compare`): two calibrations' stored outputs set side by side,
each section traced to its files, differences reported with noise references and never judged.

The stored outputs are :class:`fixtures.ReportCase`'s (``test_report``'s module docstring describes
them), copied into a store of this module's own so the regions it adds do not change the report's
store: the fixture's region, benchmark, held-back check and confirmation; an empty region (a fit
whose implausibility cut no point meets); and a region of the same fit sampled with another seed.
:class:`TestSecondSpec` adds a second calibration in a store of its own: a second model package that
holds one of the fixture's searched parameters and a spec that narrows another's range, under
another fit.

* The self-comparison, the fixture's outputs against themselves, gives every difference, shift,
  distance, Wasserstein-1 distance and total variation exactly 0 and every ratio and overlap
  exactly 1, and the comparison of an empty region with itself gives null where a ratio would be
  0/0. The fixture's 256 points over a 20 x 20 grid are too sparse for any pair to be judged
  against the total-variation null.
* The second calibration, of another model, compares no parameter without a correspondence file,
  and with one that pairs the parameters both search alike compares exactly those; the other two
  are listed as not compared, and what needs the same coordinates on both sides is withheld.
* A correspondence within one model that pairs two parameters of equal scale and range under other
  names looks each up on its own side, with benchmarks planted to differ in that pair, and leaves
  every other name paired with itself; a declared pair of other ranges is not compared.
* The positional rule of the same coordinates: a swap of two alike parameters within one model is
  compared but not aligned, and a correspondence of every parameter with itself aligns two models;
  only aligned sides have their pair grids compared, and withheld results name why.
* The pure functions are checked on synthetic arrays (a shifted sample, a shifted table, tables
  dense and sparse, a hand-worked volume interval) and ``check_comparable`` on stand-ins.
* The refusals each exit 1 and write nothing, those of a correspondence file in one table; a
  thinned posterior is read.
"""

import copy
import hashlib
import json
import os
import re
import shutil
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np
import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import (  # noqa: E402
    class_tmp_path,
    in_process_mimic,
    module_tmp_path,
    run_named_set,
    tmp_path,
    write_proposed_design,
)
from fixtures import NUMBER, SAVED_EMULATOR, ReportCase, fit_of  # noqa: E402
from mimic_bench.calibration_spec import STORE_ENV, load_calibration_spec  # noqa: E402
from mimic_bench.compare import (  # noqa: E402
    NOT_ALIGNED,
    OTHER_MODELS,
    OTHER_SCALE,
    OTHER_SIDE,
    CompareError,
    check_comparable,
    compare_document,
    compare_markdown,
    compare_regions,
    dense_enough,
    load_correspondence,
    pair_parameters,
    paired_volume,
    total_variation,
    tv_null,
    wasserstein1,
)
from mimic_bench.multi_emulator import emulate_command  # noqa: E402
from mimic_bench.provenance import sha256_bytes  # noqa: E402
from mimic_bench.report_inputs import Record, load_inputs  # noqa: E402

_MINE: dict = {}
"""The extra attributes of :class:`CompareCase`, built by its first subclass and shared."""

ZERO_KEYS = (
    "difference tv wasserstein1 median_shift_in_a_widths unit_shift shift_in_a_widths "
    "shift_in_b_widths score_difference distance_all distance_constrained_in_both "
    "chi2_per_point_difference beyond_difference largest_sigma_difference"
).split()
"""The keys whose every value is 0 in a calibration's comparison with itself."""

ONE_KEYS = "ratio interval_overlap overlap physical_ratio jaccard".split()
"""The keys whose every value is 1 in a calibration's comparison with itself."""

SECTIONS = "inputs parameters regions posteriors validation benchmarks checks confirmations".split()
"""The sections of ``compare.json`` that cite their files under ``from``."""


def correspondence_file(path: Path, pairs) -> Path:
    """``path`` holding a correspondence file of ``pairs``, each ``(a, b, reason)``."""
    entries = [dict(zip(("a", "b", "reason"), pair, strict=True)) for pair in pairs]
    path.write_text(yaml.safe_dump({"pairs": entries}, sort_keys=False))
    return path


def numbers(node, trail=()):
    """Every number of a document (``format_version`` and booleans aside) with its key trail."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key != "format_version":
                yield from numbers(value, (*trail, key))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from numbers(value, (*trail, str(index)))
    elif isinstance(node, (int, float)) and not isinstance(node, bool):
        yield trail, node


class CompareCase(ReportCase):
    """The report's stored outputs, copied, with the regions of the module docstring added."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if not _MINE:
            before = set(vars(cls))
            cls.build_extras()
            _MINE.update({k: v for k, v in vars(cls).items() if k not in before})
        for name, value in _MINE.items():
            setattr(cls, name, value)

    @classmethod
    def build_extras(cls):
        base = module_tmp_path()
        cls.mine = base / "store"
        shutil.copytree(cls.store, cls.mine)
        cls.empty_fit_path = base / "empty-fit.yaml"
        cls.empty_fit_path.write_text(
            yaml.safe_dump(dict(fit_of(), implausibility_cut=1e-9), sort_keys=False)
        )
        cls.empty_region = cls.region_of(cls.empty_fit_path)
        cls.seed1_region = cls.region_of(cls.fit_path, "--seed", "1")

    @classmethod
    def region_of(cls, fit_path, *options, spec=None, store=None, emulator=None) -> Path:
        """The region directory ``region --posterior`` adds to ``store`` (this module's) with
        ``emulator`` (the fixture's) under ``spec`` (the fixture's)."""
        store = store or cls.mine
        before = set(os.listdir(store / "regions")) if (store / "regions").is_dir() else set()
        cls.command(
            "--store",
            str(store),
            "region",
            "--spec",
            str(spec or cls.spec_path),
            "--fit",
            str(fit_path),
            "--emulator",
            emulator or cls.emulator,
            "--n",
            "256",
            "--posterior",
            "--ess",
            "20",
            "--min-draws",
            "400",
            "--max-steps",
            "60",
            *options,
        )
        [new] = set(os.listdir(store / "regions")) - before
        return store / "regions" / new

    @classmethod
    def own(cls, path: Path) -> Path:
        """The fixture file ``path`` in this module's store."""
        return cls.mine / Path(path).relative_to(cls.store)

    @classmethod
    def compare(cls, out, *arguments, spec=None, fit=None):
        return cls.main(
            "--store",
            str(cls.mine),
            "compare",
            "--spec",
            str(spec or cls.spec_path),
            "--fit",
            str(fit or cls.fit_path),
            *arguments,
            "--out",
            str(out),
        )

    @classmethod
    def mine_digest(cls) -> dict:
        """Every file of this module's store with its SHA-256."""
        return {
            str(path.relative_to(cls.mine)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(cls.mine.rglob("*"))
            if path.is_file()
        }

    @classmethod
    def everything(cls, region=None) -> list:
        """Side A and side B the fixture's outputs (B's region ``region`` when given)."""
        files = {
            "benchmark": cls.own(cls.benchmark),
            "check": cls.own(cls.check),
            "confirm": cls.own(cls.confirm),
        }
        regions = {"a": cls.own(cls.region), "b": region or cls.own(cls.region)}
        return [
            arg
            for side in "ab"
            for arg in (
                f"--{side}-region",
                str(regions[side]),
                *(a for k, f in files.items() for a in (f"--{side}-{k}", str(f))),
            )
        ]

    @staticmethod
    def document(out) -> dict:
        return json.loads((Path(out) / "compare.json").read_text())

    @staticmethod
    def why(parameters) -> dict:
        """Each not-compared row's ``(name, name_b)`` with its ``why``."""
        return {(r["name"], r["name_b"]): r["why"] for r in parameters["not_compared"]}

    def refused(self, *arguments, **options) -> str:
        out = tmp_path(self) / "compare"
        status, _, err = self.compare(out, *arguments, **options)
        self.assertEqual(status, 1, err)
        self.assertFalse(out.exists(), "a refused comparison writes nothing")
        return err

    def loaded(self, *outputs) -> list:
        """Both sides loaded from this module's store, each with the fixture's ``outputs`` (the
        names of ``load_inputs``' options)."""
        files = {k: self.own(getattr(self, k)) for k in outputs}
        with mock.patch.dict(os.environ, {STORE_ENV: str(self.mine)}):
            return [
                load_inputs(
                    self.spec_path, self.root, self.fit_path, region=self.own(self.region), **files
                )
                for _ in "ab"
            ]


class TestSelfComparison(CompareCase):
    """The fixture's outputs against themselves."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.out = class_tmp_path(cls) / "compare"
        cls.before = cls.mine_digest(), cls.runs_logged()
        cls.status, cls.stdout, cls.stderr = cls.compare(cls.out, *cls.everything())
        cls.json = cls.document(cls.out)
        cls.markdown = (cls.out / "compare.md").read_text()

    def test_it_writes_both_files_and_nothing_else(self):
        self.assertEqual(self.status, 0, self.stderr)
        self.assertEqual(sorted(os.listdir(self.out)), ["compare.json", "compare.md"])
        self.assertEqual((self.mine_digest(), self.runs_logged()), self.before)

    def test_every_difference_is_0_and_every_ratio_and_overlap_1(self):
        found = set()
        for trail, value in numbers(self.json):
            key = next(t for t in reversed(trail) if not t.isdigit())
            for keys, expected in ((ZERO_KEYS, 0.0), (ONE_KEYS, 1.0)):
                if key in keys:
                    self.assertEqual(value, expected, trail)
                    found.add(key)
        self.assertEqual(sorted(found), sorted([*ZERO_KEYS, *ONE_KEYS]))
        self.assertEqual(self.json["parameters"]["not_compared"], [])
        shape = self.json["regions"]["shape"]
        self.assertEqual((shape["judged"], shape["above_null"]), (0, None))
        self.assertEqual(shape["not_judged"], len(shape["pairs"]))

    def test_format_3_pairs_every_parameter_with_itself_and_names_no_correspondence(self):
        names = [p.name for p in self.spec.parameters.searched]
        parameters = self.json["parameters"]
        self.assertEqual(self.json["format_version"], 3)
        self.assertTrue(parameters["same"])
        self.assertEqual(parameters["pairs"], [{"a": n, "b": n, "reason": None} for n in names])
        self.assertIsNone(parameters["correspondence"])
        self.assertNotIn("correspondence", self.json["files"])
        rows = [*self.json["posteriors"]["coordinates"], *self.json["benchmarks"]["parameters"]]
        self.assertEqual({row["name_b"] == row["name"] for row in rows}, {True})

    def test_the_constrained_distance_is_0_with_its_count_beside_it(self):
        benchmarks = self.json["benchmarks"]
        self.assertIsNotNone(benchmarks["constrained_in_both"])
        self.assertEqual(benchmarks["distance_constrained_in_both"], 0.0)
        self.assertEqual(benchmarks["withheld"], {})

    def test_the_volumes_are_paired_with_no_differing_point(self):
        paired = self.json["regions"]["paired"]
        self.assertEqual((paired["jaccard"], paired["interval"]), (1.0, None))
        self.assertIsNotNone(paired["reason"])

    def test_each_sides_recorded_blocks_are_carried_whole_and_shown(self):
        """The agreement and validation blocks as recorded, and each posterior's convergence and
        lowest effective sample size."""
        agreement = json.loads(self.benchmark.read_text())["agreement"]
        validation = json.loads((self.region / "region.json").read_text())["validation"]
        convergence = json.loads((self.region / "posterior.json").read_text())["convergence"]
        lowest = min(entry["ess"] for entry in convergence["parameters"])
        for side in "ab":
            self.assertEqual(self.json["benchmarks"][f"agreement_{side}"], agreement)
            self.assertEqual(self.json["validation"][side]["region"], validation)
            self.assertEqual(
                (
                    self.json["posteriors"][side]["converged"],
                    self.json["posteriors"][side]["lowest_ess"],
                ),
                (convergence["converged"], lowest),
            )
            self.assertIn(f"Side {side.upper()} agreement", self.markdown)
            self.assertIn(f"{side.upper()} converged", self.markdown)

    def test_the_markdown_renders_the_thresholds_and_each_parameters_agreement_values(self):
        """Side A's rule as recorded; side B as a benchmark written under the absolute score
        rule records it (a margin and fraction in place of the null fraction)."""
        document = json.loads(json.dumps(self.json))
        block = document["benchmarks"]["agreement_a"]
        block["parameters"] = [
            {"name": "P", "spread": 0.123456, "interval_68_width": 0.654321, "agree": True}
        ]
        absolute = document["benchmarks"]["agreement_b"]
        del absolute["score_null_fraction"]
        absolute.update(score_margin=2.0, score_fraction=0.05)
        markdown = compare_markdown(document)
        self.assertIn(f"({block['score_null_fraction']:.6g} x the start-batch bests'", markdown)
        self.assertIn("(margin 2 + fraction 0.05 x the lowest", markdown)
        self.assertIn("| `P` | 0.123456 | 0.654321 | yes |", markdown)

    def test_every_section_names_its_files_with_their_sha256(self):
        files = self.json["files"]
        for section in SECTIONS:
            cited = self.json[section]["from"]
            self.assertTrue(cited, section)
            for tag, recorded in cited.items():
                self.assertEqual(recorded, files[tag], (section, tag))
                data = Path(recorded["file"]).read_bytes()
                self.assertEqual(sha256_bytes(data), recorded["sha256"], (section, tag))
        self.assertEqual(
            set(self.json["regions"]["from"]),
            {"a.region", "b.region", "a.region.npz", "b.region.npz"},
        )

    def test_the_markdown_holds_no_number_the_json_lacks(self):
        def text(value):
            return str(value) if isinstance(value, int) else f"{value:.6g}"

        held = {text(value) for _, value in numbers(self.json)}
        markdown = re.sub(r"`[^`]*`", " ", self.markdown)
        written = [m.group(0) for m in NUMBER.finditer(markdown)]
        self.assertTrue(written)
        self.assertEqual([n for n in written if n not in held], [])


class TestEmptyRegion(CompareCase):
    """An empty region (``ranges`` null) against itself: null where there is no meaning."""

    def test_the_comparison_succeeds_and_reports_null_not_one(self):
        region = str(self.empty_region)
        out = tmp_path(self) / "compare"
        status, _, err = self.compare(
            out, "--a-region", region, "--b-region", region, fit=self.empty_fit_path
        )
        self.assertEqual(status, 0, err)
        regions = self.document(out)["regions"]
        shape = regions["shape"]
        self.assertEqual((regions["ratio"], regions["paired"]["jaccard"]), (None, None))
        self.assertEqual(regions["difference"], 0.0)
        for key in ("tv_median", "tv_max", "above_null"):
            self.assertEqual(shape[key], None, key)
        self.assertEqual((shape["judged"], shape["not_judged"]), (0, len(shape["pairs"])))
        self.assertEqual({p["tv"] for p in shape["pairs"]}, {None})


class TestOtherRegions(CompareCase):
    def test_a_region_of_another_seed_is_unpaired_and_says_why(self):
        out = tmp_path(self) / "compare"
        status, _, err = self.compare(
            out, "--a-region", str(self.own(self.region)), "--b-region", str(self.seed1_region)
        )
        self.assertEqual(status, 0, err)
        regions = self.document(out)["regions"]
        self.assertTrue(regions["paired"].startswith("unpaired"))
        self.assertIn("seed", regions["paired"])
        self.assertNotIn("searched parameters", regions["paired"])
        self.assertEqual(regions["like_for_like"], "like for like")

    def test_a_thinned_posterior_gives_the_record_s_intervals_and_the_draws_other_values(self):
        """The copy's draws are every second step and it records ``stored_thinning`` 2: the output
        names it for that side only, its intervals are the record's (the same as A's), its
        medians and Wasserstein-1 distance those of the draws.
        """
        base = tmp_path(self) / "thinned"
        shutil.copytree(self.own(self.region), base)
        chain = np.load(base / "posterior-draws.npz")["chain"][::2]
        np.savez(base / "posterior-draws.npz", chain=chain)
        posterior = json.loads((base / "posterior.json").read_text())
        posterior["npz"]["sha256"] = sha256_bytes((base / "posterior-draws.npz").read_bytes())
        posterior["convergence"]["stored_thinning"] = 2
        (base / "posterior.json").write_text(json.dumps(posterior, indent=2) + "\n")
        out = tmp_path(self) / "compare"
        status, _, err = self.compare(
            out, "--a-region", str(self.own(self.region)), "--b-region", str(base)
        )
        self.assertEqual(status, 0, err)
        document = self.document(out)["posteriors"]
        self.assertEqual([document[s]["stored_thinning"] for s in "ab"], [1, 2])
        for row in document["coordinates"]:
            for interval in row["intervals"]:
                self.assertEqual(interval["width_a"], interval["width_b"])
            self.assertGreater(row["wasserstein1"], 0.0)


class TestSecondSpec(CompareCase):
    """Side B a second calibration in a store of its own: the package ``sage16b`` holds A's last
    searched parameter at the template's value, and B's spec narrows the first one's range; its
    region is sampled under the other fit definition. Compared with no correspondence file, and with
    one that pairs each parameter both sides search alike with itself."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        base = class_tmp_path(cls)
        names = [p.name for p in cls.spec.parameters.searched]
        cls.narrowed, cls.held = names[0], names[-1]
        cls.compared = names[1:-1]
        cls.b_range = [0.02, 0.2]
        package = cls.root / "models" / "sage16b"
        if not package.exists():
            ranges = yaml.safe_load((cls.root / "models/sage16/parameter_ranges.yaml").read_text())
            for entry in ranges["parameters"]:
                entry["searched"] = entry["searched"] and entry["name"] != cls.held
            (package / "input").mkdir(parents=True)
            (package / "parameter_ranges.yaml").write_text(yaml.safe_dump(ranges, sort_keys=False))
        raw = yaml.safe_load(cls.spec_path.read_text())
        template = yaml.safe_load((cls.root / raw["template"]).read_text())
        template["model"]["name"] = "sage16b"
        raw["template"] = "models/sage16b/input/sage16b_mini-millennium.yaml"
        (cls.root / raw["template"]).write_text(yaml.safe_dump(template, sort_keys=False))
        raw.update(model="sage16b", store=str(base / "store-b"))
        raw["parameters"]["overrides"] = [{"name": cls.narrowed, "range": cls.b_range}]
        cls.b_spec = base / "spec-b.yaml"
        cls.b_spec.write_text(yaml.safe_dump(raw, sort_keys=False))
        spec = load_calibration_spec(cls.b_spec, cls.root)
        cls.b_store = spec.store
        lines = []
        with in_process_mimic():  # 11 searched parameters and SubSteps
            write_proposed_design(spec, "train", np.random.default_rng(4).random((16, 12)).tolist())
            assert run_named_set(spec, "train", workers=4, report=lambda _: None).status == 0
            status = emulate_command(
                cls.b_spec, cls.root, ["train"], restarts=0, report=lines.append
            )
            assert status == 0, lines
        emulator = next(m.group(1) for m in map(SAVED_EMULATOR.match, lines) if m)
        cls.b_region = cls.region_of(
            cls.other_fit_path, spec=cls.b_spec, store=spec.store, emulator=emulator
        )
        arguments = (
            "--a-region",
            str(cls.own(cls.region)),
            "--b-region",
            str(cls.b_region),
            "--b-spec",
            str(cls.b_spec),
            "--b-fit",
            str(cls.other_fit_path),
            "--b-store",
            str(spec.store),
        )
        cls.out = base / "compare"
        cls.status, _, cls.stderr = cls.compare(cls.out, *arguments)
        cls.reasons = {name: f"the same quantity in both packages ({name})" for name in names}
        cls.correspondence = correspondence_file(
            base / "correspondence.yaml", [(n, n, cls.reasons[n]) for n in cls.compared]
        )
        cls.declared_out = base / "compare-declared"
        cls.declared_status, _, cls.declared_stderr = cls.compare(
            cls.declared_out, *arguments, "--correspondence", str(cls.correspondence)
        )

    def sides(self) -> list:
        """Side A with the fixture's benchmark, and side B with a copy of it as its own."""
        a = self.loaded("benchmark")[0]
        with mock.patch.dict(os.environ, {STORE_ENV: str(self.b_store)}):
            b = load_inputs(self.b_spec, self.root, self.other_fit_path, region=self.b_region)
        b.benchmark = Record(copy.deepcopy(dict(a.benchmark)), a.benchmark.path)
        return [a, b]

    def test_two_models_with_no_correspondence_compare_no_parameter(self):
        """Every parameter both sides search is listed for the models, the narrowed one too."""
        self.assertEqual(self.status, 0, self.stderr)
        document = self.document(self.out)
        parameters = document["parameters"]
        self.assertEqual(
            (parameters["same"], parameters["compared"], parameters["pairs"]), (False, [], [])
        )
        expected = {(n, n): OTHER_MODELS for n in [self.narrowed, *self.compared]}
        expected[(self.held, None)] = "searched in A only"
        self.assertEqual(self.why(parameters), expected)
        narrowed = next(r for r in parameters["not_compared"] if r["name"] == self.narrowed)
        self.assertEqual(narrowed["b"]["range"], self.b_range)
        names = [row["name"] for row in document["posteriors"]["coordinates"]]
        self.assertEqual(names, ["InertControl"])
        self.assertTrue(document["regions"]["shape"].startswith("withheld"))
        self.assertIn("searched parameters", document["regions"]["paired"])
        benchmarks = compare_document(*self.sides())["benchmarks"]
        self.assertEqual((benchmarks["distance_all"], benchmarks["parameters"]), (None, []))
        self.assertIn("distances", benchmarks["withheld"])

    def test_a_correspondence_of_the_alike_parameters_compares_exactly_those(self):
        self.assertEqual(self.declared_status, 0, self.declared_stderr)
        document = self.document(self.declared_out)
        parameters = document["parameters"]
        self.assertFalse(parameters["same"])
        self.assertEqual(parameters["compared"], self.compared)
        self.assertEqual(
            parameters["pairs"],
            [{"a": n, "b": n, "reason": self.reasons[n]} for n in self.compared],
        )
        self.assertEqual(
            self.why(parameters),
            {(self.narrowed, self.narrowed): OTHER_MODELS, (self.held, None): "searched in A only"},
        )
        names = [row["name"] for row in document["posteriors"]["coordinates"]]
        self.assertEqual(names, [*self.compared, "InertControl"])
        self.assertTrue(document["regions"]["shape"].startswith("withheld"))
        recorded = {
            "file": str(self.correspondence),
            "sha256": sha256_bytes(self.correspondence.read_bytes()),
        }
        self.assertEqual(parameters["correspondence"], recorded)
        self.assertEqual(document["files"]["correspondence"], recorded)
        self.assertEqual(parameters["from"]["correspondence"], recorded)
        inputs, files = document["inputs"], document["files"]
        self.assertNotEqual(inputs["a"]["fit_identity"], inputs["b"]["fit_identity"])
        self.assertEqual(files["b.spec"]["file"], str(self.b_spec))
        self.assertTrue(Path(files["b.region"]["file"]).is_relative_to(self.b_region))
        markdown = (self.declared_out / "compare.md").read_text()
        for name in self.compared:
            self.assertIn(self.reasons[name], markdown)

    def test_a_declared_pair_of_other_ranges_is_listed_with_both_names(self):
        """A's narrowed parameter declared with B's first compared one, whose range differs."""
        other = self.compared[0]
        path = correspondence_file(
            tmp_path(self) / "pairs.yaml", [(self.narrowed, other, self.reasons[other])]
        )
        document = compare_document(*self.sides(), load_correspondence(path))
        parameters = document["parameters"]
        self.assertEqual(parameters["compared"], [])
        self.assertIn(self.reasons[other], compare_markdown(document))
        row = next(r for r in parameters["not_compared"] if r["why"] == OTHER_SCALE)
        self.assertEqual(
            (row["name"], row["name_b"], row["reason"]), (self.narrowed, other, self.reasons[other])
        )
        self.assertNotEqual(row["a"]["range"], row["b"]["range"])
        self.assertEqual(self.why(parameters)[(other, None)], OTHER_SIDE)


class TestRenamedPair(CompareCase):
    """Within one model, a correspondence pairing A's ``X`` with B's ``Y``, the first two searched
    parameters of equal scale and range, with the benchmarks planted to differ in that pair: the
    two best values lie between the upper ends of the two 90% intervals, so each is inside one of
    them only; B's ``Y`` physical value is doubled and B's own ``X`` left as recorded; A's ``X``
    and B's ``Y`` are on the upper face and constrained, B's ``X`` on the lower face and not
    constrained, and A's first other parameter is constrained on A only. A lookup by one name
    then gives other values, and a pair constrained on one side is not counted."""

    @staticmethod
    def alike(spec) -> list:
        """The first two of ``spec``'s searched parameters of equal scale and range."""
        by_mapping = {}
        for p in spec.parameters.searched:
            by_mapping.setdefault((p.scale, tuple(p.range)), []).append(p.name)
        return next(names for names in by_mapping.values() if len(names) > 1)[:2]

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.x, cls.y = cls.alike(cls.spec)

    def test_a_multiline_reason_is_kept_whole_and_its_table_row_stays_one_row(self):
        """A literal block with a ``|``, a run of two backticks and two lines, and a quoted reason
        with a bare carriage return before a heading's mark: each verbatim in the JSON, and one row
        of the declared-pairs table's four cells in the Markdown, its line breaks as one space and
        its code span fenced by one backtick more than the longest run inside it."""
        cases = (
            (
                "|\n      one | two with ``tick``\n      second line\n",
                "one | two with ``tick``\nsecond line\n",
                "| ```one \\| two with ``tick`` second line``` |",
            ),
            ('"first\\r## second"', "first\r## second", "| `first ## second` |"),
        )
        a, b = self.loaded()
        for written, reason, shown in cases:
            with self.subTest(reason=reason):
                path = tmp_path(self) / "pairs.yaml"
                path.write_text(
                    f"pairs:\n  - a: {self.x}\n    b: {self.y}\n    reason: {written}\n"
                )
                document = compare_document(a, b, load_correspondence(path))
                [declared] = [p for p in document["parameters"]["pairs"] if p["a"] == self.x]
                self.assertEqual(declared["reason"], reason)
                lines = compare_markdown(document).splitlines()
                [row] = [line for line in lines if shown in line]
                self.assertEqual(len(re.split(r"(?<!\\)\|", row)), 6, row)

    def test_each_side_is_looked_up_by_its_own_name_and_the_others_pair_with_themselves(self):
        a, b = self.loaded("benchmark")
        names = [p.name for p in self.spec.parameters.searched]
        others = [n for n in names if n not in (self.x, self.y)]
        summary_x = next(r for r in a.summary.parameters if r.name == self.x)
        summary_y = next(r for r in b.summary.parameters if r.name == self.y)
        ia, ib = summary_x.interval(0.90).unit, summary_y.interval(0.90).unit
        low, high = sorted((ia[1], ib[1]))
        unit_x, unit_y = low + (high - low) / 3, low + 2 * (high - low) / 3
        planted = {side: copy.deepcopy(dict(i.benchmark)) for side, i in (("a", a), ("b", b))}
        best_b = planted["b"]["best"]
        planted["a"]["best"]["unit"][self.x], best_b["unit"][self.y] = unit_x, unit_y
        best_b["physical"][self.y] = 2 * best_b["physical"][self.x]
        best_b["on_face"] = {self.x: "lower", self.y: "upper"}
        planted["a"]["best"]["on_face"] = {self.x: "upper"}
        planted["a"]["constrained"], planted["b"]["constrained"] = [self.x, others[0]], [self.y]
        for side, inputs in (("a", a), ("b", b)):
            inputs.benchmark = Record(planted[side], inputs.benchmark.path)
        path = correspondence_file(tmp_path(self) / "pairs.yaml", [(self.x, self.y, "renamed")])
        document = compare_document(a, b, load_correspondence(path))
        parameters = document["parameters"]
        self.assertEqual(parameters["compared"], [n for n in names if n != self.y])
        self.assertEqual(
            parameters["pairs"],
            [
                (
                    {"a": self.x, "b": self.y, "reason": "renamed"}
                    if n == self.x
                    else {"a": n, "b": n, "reason": None}
                )
                for n in names
                if n != self.y
            ],
        )
        self.assertEqual(
            self.why(parameters), {(self.y, None): OTHER_SIDE, (self.x, self.x): OTHER_SIDE}
        )
        self.assertFalse(parameters["same"])
        [row] = [r for r in document["posteriors"]["coordinates"] if r["name"] == self.x]
        self.assertEqual(row["name_b"], self.y)
        self.assertGreater(row["wasserstein1"], 0.0)
        self.assertEqual(
            [interval["b"] for interval in row["intervals"]],
            [list(interval.unit) for interval in summary_y.intervals],
        )
        benchmarks = document["benchmarks"]
        [row] = [r for r in benchmarks["parameters"] if r["name"] == self.x]
        self.assertEqual(row["name_b"], self.y)
        self.assertEqual(row["unit_shift"], unit_y - unit_x)
        self.assertEqual(
            row["shift_in_b_widths"], row["unit_shift"] / summary_y.interval(0.68).width
        )
        self.assertNotEqual(row["unit_shift"], 0.0)
        self.assertEqual(row["physical_ratio"], 2.0)
        self.assertEqual((row["face_a"], row["face_b"]), ("upper", "upper"))
        self.assertEqual(
            (row["a_inside_b_90"], row["b_inside_a_90"]), (ib[1] > ia[1], ia[1] > ib[1])
        )
        self.assertEqual(benchmarks["constrained_in_both"], 1)
        for row in benchmarks["parameters"]:
            if row["name"] in others:
                self.assertEqual((row["name_b"], row["unit_shift"]), (row["name"], 0.0))
        markdown = compare_markdown(document)
        self.assertIn("renamed", markdown)
        self.assertIn(f"{self.x} / {self.y}", markdown)
        [headline] = [l for l in markdown.splitlines() if l.startswith("- Posterior Wasserstein")]
        self.assertIn(f"`{self.x} / {self.y}`", headline)


class TestAlignment(CompareCase):
    """The rule of the same coordinates on loaded sides: B's spec replaced by one naming another
    range or model (only the pairing reads it), and the swap or identity correspondences of the
    module docstring; the pair grids made incompatible by dropping a row and column of B's."""

    BASE = "the two sides do not search the same parameters (name, scale, range, order)"
    """``compare.json``'s withheld reason for sides whose searched parameters differ, unchanged."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.names = [p.name for p in cls.spec.parameters.searched]
        cls.x, cls.y = TestRenamedPair.alike(cls.spec)

    @staticmethod
    def respecified(inputs, model=None, ranges=None):
        """``inputs`` with a spec of ``model`` (its own when None) whose searched parameters have
        ``ranges`` (name to range) in place of their own."""
        searched = [
            SimpleNamespace(name=p.name, scale=p.scale, range=(ranges or {}).get(p.name, p.range))
            for p in inputs.spec.parameters.searched
        ]
        inputs.spec = SimpleNamespace(
            model=model or inputs.spec.model, parameters=SimpleNamespace(searched=searched)
        )
        return inputs

    def file(self, pairs):
        return load_correspondence(correspondence_file(tmp_path(self) / "pairs.yaml", pairs))

    @staticmethod
    def narrowed_grid(inputs):
        inputs.region_npz["grid_inside"] = inputs.region_npz["grid_inside"][:, :-1, :-1].copy()
        return inputs

    def test_one_model_with_another_range_withholds_with_the_base_reason(self):
        a, b = self.loaded("benchmark")
        low, high = self.spec.parameters.searched[0].range
        b = self.respecified(b, ranges={self.names[0]: (low, (low + high) / 2)})
        document = compare_document(a, b)
        self.assertEqual(self.why(document["parameters"])[(self.names[0],) * 2], OTHER_SCALE)
        self.assertEqual(document["regions"]["shape"], "withheld: " + self.BASE)
        self.assertEqual(
            document["regions"]["paired"], "unpaired: not the same searched parameters"
        )
        self.assertEqual(document["benchmarks"]["withheld"]["distances"], self.BASE)

    def test_one_model_whose_sides_search_other_names_pairs_the_shared_names_with_themselves(self):
        """A without ``Y`` and B without ``X``, with no correspondence file: every name both search
        is compared with itself, ``X`` is listed as searched in A only and ``Y`` as searched in B
        only, under its B name with A's summary null."""
        a, b = self.loaded()
        for inputs, dropped in ((a, self.y), (b, self.x)):
            searched = [p for p in inputs.spec.parameters.searched if p.name != dropped]
            inputs.spec = SimpleNamespace(
                model=inputs.spec.model, parameters=SimpleNamespace(searched=searched)
            )
        parameters = compare_document(a, b)["parameters"]
        self.assertEqual(
            parameters["compared"], [n for n in self.names if n not in (self.x, self.y)]
        )
        self.assertEqual(
            self.why(parameters),
            {(self.x, None): "searched in A only", (self.y, self.y): "searched in B only"},
        )
        [row] = [r for r in parameters["not_compared"] if r["name"] == self.y]
        self.assertIsNone(row["a"])
        self.assertIsNotNone(row["b"])

    def test_a_swap_of_two_alike_parameters_is_compared_but_not_aligned(self):
        """Both pairs compared, the coordinates withheld with the reason for alike searches, and
        the incompatible pair grid not compared."""
        a, b = self.loaded("benchmark")
        swap = self.file([(self.x, self.y, "swapped"), (self.y, self.x, "swapped")])
        document = compare_document(a, self.narrowed_grid(b), swap)
        parameters = document["parameters"]
        self.assertEqual(parameters["compared"], self.names)
        self.assertEqual((parameters["same"], parameters["not_compared"]), (False, []))
        self.assertEqual(
            [p for p in parameters["pairs"] if p["reason"]],
            [
                {"a": self.x, "b": self.y, "reason": "swapped"},
                {"a": self.y, "b": self.x, "reason": "swapped"},
            ],
        )
        self.assertEqual(document["regions"]["shape"], "withheld: " + NOT_ALIGNED)
        self.assertEqual(
            document["regions"]["paired"],
            "unpaired: not the same coordinates (alike searched parameters, not paired in order)",
        )
        self.assertEqual(document["benchmarks"]["withheld"]["distances"], NOT_ALIGNED)

    def test_two_models_align_only_through_a_correspondence_of_every_parameter(self):
        """Without a file the reason names alike searches; with every parameter paired with itself
        the coordinates are the same, so the shapes, paired volume and distances are given, and an
        incompatible pair grid is refused."""
        a, b = self.loaded("benchmark")
        b = self.respecified(b, model="another")
        unfiled = compare_document(a, b)
        self.assertEqual(unfiled["regions"]["shape"], "withheld: " + NOT_ALIGNED)
        everything = self.file([(n, n, "the same quantity") for n in self.names])
        document = compare_document(a, b, everything)
        self.assertTrue(document["parameters"]["same"])
        self.assertIsInstance(document["regions"]["shape"], dict)
        self.assertIsInstance(document["regions"]["paired"], dict)
        self.assertEqual(document["benchmarks"]["distance_all"], 0.0)
        with self.assertRaises(CompareError) as raised:
            compare_document(a, self.narrowed_grid(b), everything)
        self.assertIn("pair grids", str(raised.exception))


class TestOtherOutputs(CompareCase):
    """Outputs that differ in what they record."""

    def edited(self, name, source, edit) -> Path:
        path = tmp_path(self) / name
        document = json.loads(self.own(source).read_text())
        edit(document)
        path.write_text(json.dumps(document, indent=2) + "\n")
        return path

    def test_an_unscored_best_gives_no_point_comparison_and_says_why(self):
        unscored = self.edited(
            "benchmark.json", self.benchmark, lambda d: d["best"].update(score=None)
        )
        region = str(self.own(self.region))
        out = tmp_path(self) / "compare"
        status, _, err = self.compare(
            out,
            "--a-region",
            region,
            "--b-region",
            region,
            "--a-benchmark",
            str(unscored),
            "--b-benchmark",
            str(self.own(self.benchmark)),
        )
        self.assertEqual(status, 0, err)
        benchmarks = self.document(out)["benchmarks"]
        self.assertEqual(list(benchmarks["withheld"]), ["best points"])
        for key in ("score_a", "score_difference", "distance_all", "distance_constrained_in_both"):
            self.assertIsNone(benchmarks[key], key)
        for row in benchmarks["parameters"]:
            for key in ("unit_shift", "shift_in_a_widths", "shift_in_b_widths", "physical_ratio"):
                self.assertIsNone(row[key], key)
            self.assertEqual([row["a_inside_b_90"], row["b_inside_a_90"]], [None, None])

    def test_under_two_fit_identities_no_score_check_or_confirmation_is_differenced(self):
        a, b = self.loaded("benchmark", "check", "confirm")
        b.fit = SimpleNamespace(identity="another fit")
        document = compare_document(a, b)
        benchmarks, checks, confirmations = (
            document[k] for k in ("benchmarks", "checks", "confirmations")
        )
        self.assertEqual(list(benchmarks["withheld"]), ["score difference"])
        self.assertEqual(
            (benchmarks["score_difference"], benchmarks["score_b"]), (None, benchmarks["score_a"])
        )
        self.assertEqual(
            [list(s["withheld"]) for s in (checks, confirmations)], [["differences"]] * 2
        )
        for row in checks["statistics"]:
            self.assertIsNotNone(row["chi2_per_point_b"])
            self.assertIsNone(row["chi2_per_point_difference"])
        for row in confirmations["statistics"]:
            self.assertIsNotNone(row["largest_sigma_b"])
            self.assertIsNone(row["largest_sigma_difference"])
        self.assertIn("Withheld: score difference", compare_markdown(document))

    def test_checks_of_other_definitions_keep_their_values_and_give_no_differences(self):
        other = self.edited(
            "check.json", self.check, lambda d: d["check_definition"].update(identity="other")
        )
        out = tmp_path(self) / "compare"
        arguments = self.everything()
        arguments[arguments.index("--b-check") + 1] = str(other)
        status, _, err = self.compare(out, *arguments)
        self.assertEqual(status, 0, err)
        checks = self.document(out)["checks"]
        self.assertFalse(checks["definitions"]["same"])
        self.assertEqual(checks["definitions"]["b"], "other")
        for row in checks["statistics"]:
            self.assertIsNotNone(row["chi2_per_point_a"])
            self.assertIsNotNone(row["chi2_per_point_b"])
            self.assertIsNone(row["chi2_per_point_difference"])
            self.assertIsNone(row["beyond_difference"])

    def test_confirmations_of_other_rules_keep_their_values_and_give_no_differences(self):
        other = self.edited("confirm.json", self.confirm, lambda d: d.update(rule_version=1))
        arguments = self.everything()
        arguments[arguments.index("--b-confirm") + 1] = str(other)
        out = tmp_path(self) / "compare"
        status, _, err = self.compare(out, *arguments)
        self.assertEqual(status, 0, err)
        confirmations = self.document(out)["confirmations"]
        self.assertEqual(
            (confirmations["rules"]["same"], confirmations["boxes"]["same"]), (False, True)
        )
        self.assertEqual(confirmations["rules"]["b"], 1)
        for row in confirmations["statistics"]:
            self.assertIsNotNone(row["largest_sigma_a"])
            self.assertIsNotNone(row["largest_sigma_b"])
            self.assertIsNone(row["largest_sigma_difference"])
            self.assertIsNotNone(row["column_a"])

    def test_confirmations_of_equal_file_ranges_and_other_volumes_give_no_differences(self):
        """Tree files 0 to 511 of another simulation cover another volume: the boxes are not the
        same box, however equal their file ranges."""

        def smaller(document):
            document["box"]["volume_mpc3_h3"] /= 8

        other = self.edited("confirm.json", self.confirm, smaller)
        arguments = self.everything()
        arguments[arguments.index("--b-confirm") + 1] = str(other)
        out = tmp_path(self) / "compare"
        status, _, err = self.compare(out, *arguments)
        self.assertEqual(status, 0, err)
        confirmations = self.document(out)["confirmations"]
        a_box, b_box = (confirmations["boxes"][s]["box"] for s in "ab")
        self.assertEqual(
            (a_box["first_file"], a_box["last_file"]), (b_box["first_file"], b_box["last_file"])
        )
        self.assertEqual(b_box["volume_mpc3_h3"], a_box["volume_mpc3_h3"] / 8)
        self.assertEqual(
            (confirmations["rules"]["same"], confirmations["boxes"]["same"]), (True, False)
        )
        for row in confirmations["statistics"]:
            self.assertIsNotNone(row["largest_sigma_b"])
            self.assertIsNone(row["largest_sigma_difference"])

    def test_checks_of_other_limits_keep_the_chi_squared_difference_only(self):
        other = self.edited(
            "check.json",
            self.check,
            lambda d: d["check"].update(sigma_limit=d["check"]["sigma_limit"] + 1),
        )
        arguments = self.everything()
        arguments[arguments.index("--b-check") + 1] = str(other)
        out = tmp_path(self) / "compare"
        status, _, err = self.compare(out, *arguments)
        self.assertEqual(status, 0, err)
        checks = self.document(out)["checks"]
        self.assertTrue(checks["definitions"]["same"])
        self.assertFalse(checks["limits"]["same_sigma_limit"])
        self.assertEqual(
            checks["limits"]["b"]["sigma_limit"], checks["limits"]["a"]["sigma_limit"] + 1
        )
        for row in checks["statistics"]:
            self.assertEqual(row["chi2_per_point_difference"], 0.0)
            self.assertIsNone(row["beyond_difference"])
            self.assertIsNotNone(row["beyond_a"])

    def test_a_paired_interval_of_two_loaded_regions_reaches_the_json_and_the_markdown(self):
        """The fixture's region read twice, B's non-implausible array with its first three
        non-implausible points cleared: three points only in A, so the volume difference is
        ``-3 / n`` with the Clopper-Pearson interval of 0 of 3 mapped by ``(2 p - 1) m / n``."""
        a, b = self.loaded()
        verdicts = b.region_npz["non_implausible"].copy()
        verdicts[np.flatnonzero(verdicts)[:3]] = False
        b.region_npz["non_implausible"] = verdicts
        n = verdicts.size
        paired = compare_regions(a, b, None)["paired"]
        high = (2 * (1 - 0.025 ** (1 / 3)) - 1) * 3 / n
        self.assertAlmostEqual(paired["difference"], -3 / n, delta=1e-12)
        self.assertAlmostEqual(paired["interval"][0], -3 / n, delta=1e-12)
        self.assertAlmostEqual(paired["interval"][1], high, delta=1e-12)
        self.assertEqual(paired["only_a"], 3)
        markdown = compare_markdown(compare_document(a, b))
        self.assertIn(f"{-3 / n:.6g} to {high:.6g}", markdown)


class TestRefusals(CompareCase):
    """Each control exits 1 for the cause it names and writes nothing."""

    def test_an_out_that_exists_or_lies_inside_a_store(self):
        region = str(self.own(self.region))
        arguments = ["--a-region", region, "--b-region", region]
        existing = tmp_path(self) / "compare"
        existing.mkdir()
        status, _, err = self.compare(existing, *arguments)
        self.assertEqual((status, os.listdir(existing)), (1, []), err)
        for inside in (self.mine / "compare", self.mine / "runs" / "compare"):
            status, _, err = self.compare(inside, *arguments)
            self.assertEqual(status, 1, err)
            self.assertFalse(inside.exists())

    def test_a_benchmark_of_another_region(self):
        err = self.refused(*self.everything(region=self.seed1_region))
        self.assertIn("region SHA-256", err)

    def test_checks_and_confirmations_given_without_the_benchmarks_that_link_them(self):
        region = str(self.own(self.region))
        for option, file in (("check", self.check), ("confirm", self.confirm)):
            with self.subTest(option=option):
                err = self.refused(
                    "--a-region",
                    region,
                    "--b-region",
                    region,
                    f"--a-{option}",
                    str(self.own(file)),
                    f"--b-{option}",
                    str(self.own(file)),
                )
                self.assertIn("--a-benchmark", err)
                self.assertIn("--b-benchmark", err)

    def test_each_refused_correspondence_file_names_what_is_at_fault(self):
        """Each case's file text (None: no file), and what the refusal names besides the file: the
        loader's key and line, the dotted key, or the name at fault."""
        x, y = (p.name for p in self.spec.parameters.searched[:2])
        entry = f"{{a: {x}, b: {x}, reason: r}}"
        cases = (
            ("unreadable", None, ""),
            ("not YAML", "pairs: [a\n", "line 2"),
            ("repeated key", f"pairs: [{entry}]\npairs: []\n", ("pairs", "line 2")),
            ("non-scalar key", "? [k]\n: 1\n", ("['k']", "line 1")),
            ("not a mapping", "- a\n", "pairs"),
            ("unknown key", f"pairs: [{entry}]\nextra: 1\n", "extra"),
            ("missing key", "{}\n", "pairs"),
            ("not a list", "pairs: x\n", "pairs"),
            ("empty list", "pairs: []\n", "pairs"),
            ("entry not a mapping", "pairs: [x]\n", "pairs[0]"),
            ("unknown entry key", f"pairs: [{{a: {x}, b: {x}, reason: r, c: 1}}]\n", "pairs[0].c"),
            (
                "non-string entry key",
                f"pairs: [{{a: {x}, b: {x}, reason: r, 1: z}}]\n",
                "pairs[0].1",
            ),
            ("missing entry key", f"pairs: [{entry}, {{a: {y}, b: {y}}}]\n", "pairs[1].reason"),
            ("non-string entry", f"pairs: [{{a: {x}, b: 3, reason: r}}]\n", "pairs[0].b"),
            ("empty string", f"pairs: [{{a: {x}, b: {x}, reason: ''}}]\n", "pairs[0].reason"),
            ("a not searched on A", "pairs: [{a: Absent, b: B, reason: r}]\n", "'Absent'"),
            ("b not searched on B", f"pairs: [{{a: {x}, b: Absent, reason: r}}]\n", "'Absent'"),
            ("a twice", f"pairs: [{entry}, {{a: {x}, b: {y}, reason: r}}]\n", repr(x)),
            ("b twice", f"pairs: [{entry}, {{a: {y}, b: {x}, reason: r}}]\n", repr(x)),
            ("tag that fails", f"pairs: [{{a: {x}, b: {x}, reason: !!int abc}}]\n", "'abc'"),
            ("unhashable key", "? !!set {k: null}\n: 1\n", "unhashable"),
            (
                "bool tag that fails",
                f"pairs: [{{a: {x}, b: {x}, reason: !!bool maybe}}]\n",
                "maybe",
            ),
            (
                "timestamp tag that fails",
                f"pairs: [{{a: {x}, b: {x}, reason: !!timestamp yesterday}}]\n",
                "",
            ),
        )
        a, b = self.loaded()
        region = str(self.own(self.region))
        for label, text, named in cases:
            with self.subTest(label):
                path = tmp_path(self) / f"{label}.yaml"
                if text is not None:
                    path.write_text(text)
                with self.assertRaises(CompareError) as raised:
                    compare_document(a, b, load_correspondence(path))
                for message in (
                    str(raised.exception),
                    self.refused(
                        "--a-region", region, "--b-region", region, "--correspondence", str(path)
                    ),
                ):
                    self.assertIn(str(path), message)
                    for token in named if isinstance(named, tuple) else (named,):
                        self.assertIn(token, message)

    def test_a_benchmark_given_for_one_side_only(self):
        err = self.refused(
            "--a-region",
            str(self.own(self.region)),
            "--b-region",
            str(self.own(self.region)),
            "--a-benchmark",
            str(self.own(self.benchmark)),
        )
        self.assertIn("--a-benchmark", err)
        self.assertIn("--b-benchmark", err)


def stand_in(suffix: str) -> SimpleNamespace:
    """What :func:`pair_parameters` and :func:`check_comparable` read of one loaded side, of a
    calibration of one parameter."""
    searched = [SimpleNamespace(name="p", scale="log", range=(1.0, 2.0))]
    return SimpleNamespace(
        spec=SimpleNamespace(model="m", parameters=SimpleNamespace(searched=searched)),
        files={
            "posterior": (Path(f"posterior-{suffix}.json"), "x"),
            "region.npz": (Path(f"region-{suffix}.npz"), "x"),
        },
        summary=SimpleNamespace(levels=(0.68, 0.9)),
        region_npz={"pairs": np.array([[0, 1]]), "grid_inside": np.ones((1, 2, 2))},
    )


class TestComparable(unittest.TestCase):
    """:func:`check_comparable` refuses two sides that differ in the one thing each case changes,
    naming both files, and accepts two that do not, and pair grids of two sides that search other
    parameters."""

    CASES = (
        ("posterior levels", "posterior-a.json", "summary", "levels", (0.68, 0.95)),
        ("pair grids", "region-a.npz", "region_npz", "grid_inside", np.ones((1, 3, 3))),
        ("pair grids", "region-a.npz", "region_npz", "pairs", np.array([[0, 2]])),
    )

    def test_another_range_or_scale_is_not_the_same_and_its_other_grid_is_comparable(self):
        """Two alike sides are the same and comparable. The range and the scale each drive the
        pairing: a side of another one has its one pair not compared, so the sides are not the
        same and their pair grids, of other shapes, are not compared."""
        self.assertTrue(pair_parameters(stand_in("a"), stand_in("b"))["same"])
        check_comparable(stand_in("a"), stand_in("b"), True)
        for key, value in (("range", (1.0, 3.0)), ("scale", "linear")):
            with self.subTest(key=key):
                other = stand_in("b")
                setattr(other.spec.parameters.searched[0], key, value)
                other.region_npz["grid_inside"] = np.ones((1, 3, 3))
                pairing = pair_parameters(stand_in("a"), other)
                self.assertEqual((pairing["same"], pairing["pairs"]), (False, []))
                self.assertEqual(pairing["unpaired"], [("p", "p", OTHER_SCALE, None)])
                check_comparable(stand_in("a"), other, pairing["same"])

    @staticmethod
    def side(model, *names):
        """A side of ``model`` searching ``names``, each log-scaled over one range."""
        searched = [SimpleNamespace(name=n, scale="log", range=(1.0, 2.0)) for n in names]
        return SimpleNamespace(
            spec=SimpleNamespace(model=model, parameters=SimpleNamespace(searched=searched))
        )

    @staticmethod
    def declared(*pairs):
        return {"file": "f", "pairs": [{"a": a, "b": b, "reason": "r"} for a, b in pairs]}

    def test_an_aligned_rename_gives_the_same_coordinates(self):
        """A searching ``X, Z`` and B ``Y, Z`` with ``X`` declared as ``Y``: within one model ``Z``
        pairs with itself; across two models only with ``Z`` declared too."""
        for b_model, pairs, same in (
            ("m", [("X", "Y")], True),
            ("n", [("X", "Y"), ("Z", "Z")], True),
            ("n", [("X", "Y")], False),
        ):
            with self.subTest(b_model=b_model, pairs=pairs):
                pairing = pair_parameters(
                    self.side("m", "X", "Z"), self.side(b_model, "Y", "Z"), self.declared(*pairs)
                )
                self.assertEqual(pairing["same"], same)
                self.assertEqual(pairing["unaligned"] is None, same)

    def test_a_b_searched_on_side_a_only_is_refused(self):
        """A searching ``X, Z`` and B ``Y, Z`` with ``X`` declared as itself: refused at its
        ``b``, which A searches and B does not."""
        with self.assertRaises(CompareError) as raised:
            pair_parameters(
                self.side("m", "X", "Z"), self.side("m", "Y", "Z"), self.declared(("X", "X"))
            )
        self.assertIn("pairs[0].b: 'X'", str(raised.exception))

    def test_each_difference_is_refused_naming_both_files(self):
        for what, file, where, key, value in self.CASES:
            with self.subTest(what=what, key=key):
                other = stand_in("b")
                node = getattr(other, where)
                if isinstance(node, dict):
                    node[key] = value
                else:
                    setattr(node, key, value)
                with self.assertRaises(CompareError) as raised:
                    check_comparable(stand_in("a"), other, True)
                message = str(raised.exception)
                self.assertIn(what, message)
                self.assertIn(file, message)
                self.assertIn(file.replace("-a.", "-b."), message)


class TestControls(unittest.TestCase):
    """The pure functions on synthetic arrays."""

    def test_wasserstein1_of_a_shifted_sample_is_the_shift_and_of_a_resample_about_0(self):
        rng = np.random.default_rng(0)
        x = rng.random(5000)
        self.assertAlmostEqual(wasserstein1(x, x + 0.05), 0.05, delta=1e-9)
        self.assertLess(wasserstein1(rng.random(20000), rng.random(20000)), 0.01)

    def test_a_table_shifted_by_one_cell_is_beyond_the_null_and_itself_is_not(self):
        table = np.zeros((20, 20))
        table[:, ::2] = 25
        shifted = np.roll(table, 1, axis=1)
        median, p95 = tv_null(table, shifted)
        self.assertAlmostEqual(total_variation(table, shifted), 1.0, delta=1e-12)
        self.assertGreater(1.0, p95)
        self.assertLess(median, p95)
        self.assertEqual(total_variation(table, table), 0.0)
        self.assertLessEqual(0.0, p95)
        self.assertIsNone(total_variation(table, np.zeros((20, 20))))

    def test_a_pair_is_judged_when_each_side_averages_5_a_cell_over_the_cells_either_occupies(self):
        def cells(count, first, last):
            table = np.zeros(400)
            table[first:last] = count
            return table

        cases = (
            ("5 a cell on the same 10 cells", cells(5, 0, 10), cells(5, 0, 10), True),
            ("B 4 a cell", cells(5, 0, 10), cells(4, 0, 10), False),
            ("10 cells each, 20 occupied: 2.5 a cell", cells(5, 0, 10), cells(5, 10, 20), False),
            ("10 a cell on 20 cells against 10", cells(10, 0, 20), cells(10, 0, 10), True),
            ("no counts", np.zeros(400), np.zeros(400), False),
        )
        for label, a, b, judged in cases:
            with self.subTest(label):
                self.assertIs(dense_enough(a, b), judged)

    def test_the_paired_interval_equals_its_hand_value_on_six_points(self):
        """A holds points 0 to 2 and B none: three points only in A, so ``c / m`` is 0 of 3, whose
        Clopper-Pearson interval is [0, 1 - 0.025^(1/3)], mapped by ``(2 p - 1) m / n``."""
        a = np.array([1, 1, 1, 0, 0, 0], dtype=bool)
        result = paired_volume(a, np.zeros(6, dtype=bool))
        high = (2 * (1 - 0.025 ** (1 / 3)) - 1) * 3 / 6
        self.assertAlmostEqual(result["interval"][0], -0.5, delta=1e-9)
        self.assertAlmostEqual(result["interval"][1], high, delta=1e-9)
        self.assertEqual((result["difference"], result["jaccard"]), (-0.5, 0.0))
        same = paired_volume(a, a)
        self.assertEqual((same["interval"], same["jaccard"], same["difference"]), (None, 1.0, 0.0))
        self.assertIsNone(paired_volume(~a & a, ~a & a)["jaccard"])


if __name__ == "__main__":
    unittest.main()
