"""``compare`` (:mod:`mimic_bench.compare`): two calibrations' stored outputs set side by side,
every number traced to its file, differences reported with noise references and never judged.

The stored outputs are :class:`test_report.ReportCase`'s (the module docstring there describes
them), copied into a store of this module's own so the regions it adds do not change the report's
store: the fixture's region, benchmark, held-back check and confirmation; an empty region (a fit
whose implausibility cut no point meets); a region of another fit definition; and a region of the
same fit sampled with another seed.

* The self-comparison, the fixture's outputs against themselves, gives every difference, shift,
  distance, Wasserstein-1 distance and total variation exactly 0 and every ratio and overlap
  exactly 1, and the comparison of an empty region with itself gives null where a ratio would be
  0/0.
* The pure functions are checked on synthetic arrays (a shifted sample, a shifted table, a
  hand-worked volume interval) and ``check_comparable`` on stand-ins that differ in one thing each.
* The refusals each exit 1 and write nothing; a thinned posterior and a second spec are read.
"""

import collections
import hashlib
import json
import math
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

from common import class_tmp_path, in_process_mimic, module_tmp_path, tmp_path  # noqa: E402
from mimic_bench.calibration_spec import STORE_ENV  # noqa: E402
from mimic_bench.compare import (  # noqa: E402
    CompareError,
    check_comparable,
    compare_document,
    compare_markdown,
    compare_regions,
    paired_volume,
    total_variation,
    tv_null,
    wasserstein1,
)
from mimic_bench.provenance import sha256_bytes  # noqa: E402
from mimic_bench.report import load_inputs  # noqa: E402
from test_report import NUMBER, ReportCase, fit_of  # noqa: E402

_MINE: dict = {}
"""The extra attributes of :class:`CompareCase`, built by its first subclass and shared."""

ZERO_KEYS = (
    "difference tv tv_median tv_max wasserstein1 median_shift_in_a_widths unit_shift "
    "shift_in_a_widths shift_in_b_widths score_difference distance_all "
    "distance_constrained_in_both "
    "chi2_per_point_difference beyond_difference largest_sigma_difference max_abs_difference "
    "above_null"
).split()
"""The keys whose every value is 0 in a calibration's comparison with itself."""

ONE_KEYS = "ratio interval_overlap overlap physical_ratio jaccard".split()
"""The keys whose every value is 1 in a calibration's comparison with itself."""


def leaves(node, trail=()):
    """Every ``{"value", "from"}`` leaf of a document with its key trail."""
    if isinstance(node, dict) and {"value", "from"} <= set(node):
        yield trail, node
    elif isinstance(node, dict):
        for key, value in node.items():
            yield from leaves(value, (*trail, key))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from leaves(value, (*trail, str(index)))


def bare_numbers(node, found=None):
    """The numbers of a document that are not inside a leaf (``format_version`` aside)."""
    found = [] if found is None else found
    if not isinstance(node, (dict, list)):
        return found
    if isinstance(node, dict) and {"value", "from"} <= set(node):
        return found
    items = node.items() if isinstance(node, dict) else enumerate(node)
    for key, value in items if isinstance(node, (dict, list)) else ():
        if key == "format_version":
            continue
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            found.append((key, value))
        bare_numbers(value, found)
    return found


class CompareCase(ReportCase):
    """The report's stored outputs, copied, with the regions of the module docstring added."""

    @classmethod
    def setUpClass(cls):
        # Built here, not through ReportCase's own cache: its directories are removed when this
        # module finishes, which must not leave test_report a cache pointing at them.
        if not _MINE:
            before = set(vars(cls))
            with in_process_mimic():
                cls.build()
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
        cls.other_region = cls.region_of(cls.other_fit_path)
        cls.seed1_region = cls.region_of(cls.fit_path, "--seed", "1")

    @classmethod
    def region_of(cls, fit_path, *options) -> Path:
        """The region directory ``region --posterior`` adds to this module's store."""
        before = set(os.listdir(cls.mine / "regions"))
        cls.command(
            "--store", str(cls.mine), "region", "--spec", str(cls.spec_path), "--fit",
            str(fit_path), "--emulator", cls.emulator, "--n", "256", "--posterior", "--ess", "20",
            "--min-draws", "400", "--max-steps", "60", *options,
        )  # fmt: skip
        [new] = set(os.listdir(cls.mine / "regions")) - before
        return cls.mine / "regions" / new

    @classmethod
    def own(cls, path: Path) -> Path:
        """The fixture file ``path`` in this module's store."""
        return cls.mine / Path(path).relative_to(cls.store)

    @classmethod
    def compare(cls, out, *arguments, spec=None, fit=None):
        return cls.main(
            "--store", str(cls.mine), "compare", "--spec", str(spec or cls.spec_path), "--fit",
            str(fit or cls.fit_path), *arguments, "--out", str(out),
        )  # fmt: skip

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
                f"--{side}-region", str(regions[side]),
                *(a for k, f in files.items() for a in (f"--{side}-{k}", str(f))),
            )
        ]  # fmt: skip

    @staticmethod
    def document(out) -> dict:
        return json.loads((Path(out) / "compare.json").read_text())

    def refused(self, *arguments, **options) -> str:
        out = tmp_path(self) / "compare"
        status, _, err = self.compare(out, *arguments, **options)
        self.assertEqual(status, 1, err)
        self.assertFalse(out.exists(), "a refused comparison writes nothing")
        return err

    def variant(self, name, spec_edit, posterior_edit=None) -> tuple[Path, Path]:
        """A second spec (the store the same, its bytes not) and a copy of the fixture region
        recorded under it, its posterior edited by ``posterior_edit``."""
        base = tmp_path(self) / name
        base.mkdir()
        raw = yaml.safe_load(self.spec_path.read_text())
        spec_edit(raw)
        spec = base / "spec.yaml"
        spec.write_text(yaml.safe_dump(raw, sort_keys=False))
        copy_ = base / "region"
        shutil.copytree(self.own(self.region), copy_)
        region = json.loads((copy_ / "region.json").read_text())
        region["spec"]["sha256"] = sha256_bytes(spec.read_bytes())
        (copy_ / "region.json").write_text(json.dumps(region, indent=2) + "\n")
        posterior = json.loads((copy_ / "posterior.json").read_text())
        posterior["spec"] = region["spec"]
        posterior["region"]["sha256"] = sha256_bytes((copy_ / "region.json").read_bytes())
        if posterior_edit is not None:
            posterior_edit(posterior)
        (copy_ / "posterior.json").write_text(json.dumps(posterior, indent=2) + "\n")
        return spec, copy_


class TestSelfComparison(CompareCase):
    """The fixture's outputs against themselves."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.out = class_tmp_path(cls) / "compare"
        cls.before = cls.mine_digest(), cls.runs_logged()
        cls.status, cls.stdout, cls.stderr = cls.compare(cls.out, *cls.everything())
        cls.json = cls.document(cls.out)

    def test_it_writes_both_files_and_nothing_else(self):
        self.assertEqual(self.status, 0, self.stderr)
        self.assertEqual(sorted(os.listdir(self.out)), ["compare.json", "compare.md"])
        self.assertEqual((self.mine_digest(), self.runs_logged()), self.before)

    def test_every_difference_is_0_and_every_ratio_and_overlap_1(self):
        found = collections.Counter()
        for trail, leaf in leaves(self.json):
            key = next(t for t in reversed(trail) if not t.isdigit())
            for keys, expected in ((ZERO_KEYS, 0.0), (ONE_KEYS, 1.0)):
                if key in keys and leaf["value"] is not None:
                    self.assertEqual(leaf["value"], expected, trail)
                    found[key] += 1
        self.assertEqual(sorted(found), sorted([*ZERO_KEYS, *ONE_KEYS]))
        shape = self.json["regions"]["shape"]
        self.assertEqual(shape["above_null"]["value"], 0)
        self.assertEqual(shape["judged"]["value"], len(shape["pairs"]))

    def test_the_constrained_distance_is_0_with_its_count_beside_it(self):
        benchmarks = self.json["benchmarks"]
        self.assertIsNotNone(benchmarks["constrained_in_both"]["value"])
        self.assertEqual(benchmarks["distance_constrained_in_both"]["value"], 0.0)

    def test_the_volumes_are_paired_with_no_differing_point(self):
        paired = self.json["regions"]["paired"]
        self.assertEqual(paired["jaccard"]["value"], 1.0)
        self.assertEqual(paired["interval"], None)
        self.assertIsNotNone(paired["reason"])
        self.assertEqual(paired["jaccard"]["from"], ["a.region.npz", "b.region.npz"])

    def test_each_sides_whole_recorded_agreement_block_is_carried_and_shown(self):
        stored = json.loads(self.benchmark.read_text())["agreement"]
        for side in "ab":
            carried = self.json["benchmarks"][f"agreement_{side}"]
            self.assertEqual(sorted(carried), sorted(stored))
            self.assertEqual([v["value"] for v in carried["best_scores"]], stored["best_scores"])
            self.assertEqual(len(carried["parameters"]), len(stored["parameters"]))
            self.assertEqual(carried["spread"]["from"], [f"{side}.benchmark"])
            self.assertIn(f"Side {side.upper()} agreement", (self.out / "compare.md").read_text())

    def test_the_markdown_renders_the_thresholds_and_each_parameters_agreement_values(self):
        document = json.loads(json.dumps(self.json))
        leaf = lambda value: {"value": value, "from": ["a.benchmark"]}  # noqa: E731
        block = document["benchmarks"]["agreement_a"]
        block["parameters"] = [
            {
                "name": "P",
                "spread": leaf(0.123456),
                "interval_68_width": leaf(0.654321),
                "agree": True,
            }
        ]
        markdown = compare_markdown(document)
        self.assertIn(f"margin {block['score_margin']['value']:.6g}", markdown)
        self.assertIn(f"fraction {block['score_fraction']['value']:.6g}", markdown)
        self.assertIn("| `P` | 0.123456 | 0.654321 | yes |", markdown)

    def test_every_number_has_a_source_file_and_its_sha256(self):
        files = self.json["files"]
        self.assertEqual(bare_numbers(self.json), [])
        self.assertTrue(list(leaves(self.json)))
        for trail, leaf in leaves(self.json):
            self.assertTrue(leaf["from"], trail)
            for tag in leaf["from"]:
                recorded = files[tag]
                data = Path(recorded["file"]).read_bytes()
                self.assertEqual(sha256_bytes(data), recorded["sha256"])

    def test_the_markdown_holds_no_number_the_json_lacks(self):
        def text(value):
            return str(value) if isinstance(value, int) else f"{value:.6g}"

        held = {text(leaf["value"]) for _, leaf in leaves(self.json) if leaf["value"] is not None}
        markdown = re.sub(r"`[^`]*`", " ", (self.out / "compare.md").read_text())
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
        self.assertEqual(regions["ratio"]["value"], None)
        self.assertEqual(regions["paired"]["jaccard"]["value"], None)
        self.assertEqual(regions["difference"]["value"], 0.0)
        for key in ("tv_median", "tv_max", "above_null"):
            self.assertEqual(shape[key]["value"], None, key)
        self.assertEqual(shape["judged"]["value"], 0)
        self.assertEqual(shape["not_judged"]["value"], len(shape["pairs"]))
        self.assertEqual({p["tv"]["value"] for p in shape["pairs"]}, {None})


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
        names it for that side only and marks that side's interval check informational, its
        intervals are the record's (the same as A's), its medians and Wasserstein-1 distance those
        of the draws.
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
        self.assertEqual(document["a"]["stored_thinning"]["value"], 1)
        self.assertEqual(document["b"]["stored_thinning"]["value"], 2)
        self.assertEqual(
            [document[s]["interval_check"]["informational"] for s in "ab"], [False, True]
        )
        a_check, b_check = (document[s]["interval_check"] for s in "ab")
        self.assertEqual((a_check["max_abs_difference"]["value"], a_check["reason"]), (0.0, None))
        self.assertEqual(b_check["max_abs_difference"]["value"], None)
        self.assertIsNotNone(b_check["reason"])
        for row in document["coordinates"]:
            for interval in row["intervals"]:
                self.assertEqual(interval["width_a"]["value"], interval["width_b"]["value"])
            self.assertGreater(row["wasserstein1"]["value"], 0.0)


class TestSecondSpec(CompareCase):
    def test_a_second_spec_holding_a_value_another_way_loads_and_compares(self):
        spec, region = self.variant("held", lambda raw: raw.pop("switches"))
        out = tmp_path(self) / "compare"
        status, _, err = self.compare(
            out, "--a-region", str(self.own(self.region)), "--b-region", str(region),
            "--b-spec", str(spec),
        )  # fmt: skip
        self.assertEqual(status, 0, err)
        files = self.document(out)["files"]
        self.assertNotEqual(files["a.spec"]["sha256"], files["b.spec"]["sha256"])
        self.assertEqual(files["b.spec"]["file"], str(spec))

    def test_a_second_spec_read_under_another_fit_identity_is_refused(self):
        spec, region = self.variant("held", lambda raw: raw.pop("switches"))
        err = self.refused(
            "--a-region", str(self.own(self.region)), "--b-region", str(region),
            "--b-spec", str(spec), "--b-fit", str(self.other_fit_path),
        )  # fmt: skip
        self.assertIn("fit_definition.identity", err)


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
            out, "--a-region", region, "--b-region", region, "--a-benchmark", str(unscored),
            "--b-benchmark", str(self.own(self.benchmark)),
        )  # fmt: skip
        self.assertEqual(status, 0, err)
        benchmarks = self.document(out)["benchmarks"]
        self.assertIsNotNone(benchmarks["not_compared"])
        for key in ("score_a", "score_difference", "distance_all", "distance_constrained_in_both"):
            self.assertIsNone(benchmarks[key]["value"], key)
        for row in benchmarks["parameters"]:
            for key in ("unit_shift", "shift_in_a_widths", "shift_in_b_widths", "physical_ratio"):
                self.assertIsNone(row[key]["value"], key)
            self.assertEqual([row["a_inside_b_90"], row["b_inside_a_90"]], [None, None])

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
            self.assertIsNotNone(row["chi2_per_point_a"]["value"])
            self.assertIsNotNone(row["chi2_per_point_b"]["value"])
            self.assertIsNone(row["chi2_per_point_difference"]["value"])
            self.assertIsNone(row["beyond_difference"]["value"])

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
        self.assertEqual(confirmations["rules"]["b"]["value"], 1)
        for row in confirmations["statistics"]:
            self.assertIsNotNone(row["largest_sigma_a"]["value"])
            self.assertIsNotNone(row["largest_sigma_b"]["value"])
            self.assertIsNone(row["largest_sigma_difference"]["value"])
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
            (a_box["first_file"]["value"], a_box["last_file"]["value"]),
            (b_box["first_file"]["value"], b_box["last_file"]["value"]),
        )
        self.assertEqual(b_box["volume_mpc3_h3"]["value"], a_box["volume_mpc3_h3"]["value"] / 8)
        self.assertEqual(
            (confirmations["rules"]["same"], confirmations["boxes"]["same"]), (True, False)
        )
        for row in confirmations["statistics"]:
            self.assertIsNotNone(row["largest_sigma_b"]["value"])
            self.assertIsNone(row["largest_sigma_difference"]["value"])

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
            checks["limits"]["b"]["sigma_limit"]["value"],
            checks["limits"]["a"]["sigma_limit"]["value"] + 1,
        )
        for row in checks["statistics"]:
            self.assertEqual(row["chi2_per_point_difference"]["value"], 0.0)
            self.assertIsNone(row["beyond_difference"]["value"])
            self.assertIsNotNone(row["beyond_a"]["value"])

    def test_a_paired_interval_of_two_loaded_regions_reaches_the_json_and_the_markdown(self):
        """The fixture's region read twice, B's non-implausible array with its first three
        non-implausible points cleared: three points only in A, so the volume difference is
        ``-3 / n`` with the Clopper-Pearson interval of 0 of 3 mapped by ``(2 p - 1) m / n``."""
        with mock.patch.dict(os.environ, {STORE_ENV: str(self.mine)}):
            a, b = (
                load_inputs(self.spec_path, self.root, self.fit_path, region=self.own(self.region))
                for _ in "ab"
            )
        verdicts = b.region_npz["non_implausible"].copy()
        verdicts[np.flatnonzero(verdicts)[:3]] = False
        b.region_npz["non_implausible"] = verdicts
        n = verdicts.size
        paired = compare_regions(a, b)["paired"]
        high = (2 * (1 - 0.025 ** (1 / 3)) - 1) * 3 / n
        self.assertAlmostEqual(paired["difference"]["value"], -3 / n, delta=1e-12)
        self.assertAlmostEqual(paired["interval"][0]["value"], -3 / n, delta=1e-12)
        self.assertAlmostEqual(paired["interval"][1]["value"], high, delta=1e-12)
        self.assertEqual(paired["only_a"]["value"], 3)
        markdown = compare_markdown(compare_document(a, b))
        self.assertIn(f"{-3 / n:.6g} to {high:.6g}", markdown)


class TestRefusals(CompareCase):
    """Each control exits 1 for the cause it names and writes nothing."""

    def test_a_different_fit_definition_identity(self):
        err = self.refused(
            "--a-region", str(self.own(self.region)), "--b-region", str(self.other_region),
            "--b-fit", str(self.other_fit_path),
        )  # fmt: skip
        self.assertIn("fit definition identities differ", err)
        for path in (self.fit_path, self.other_fit_path):
            self.assertIn(os.path.realpath(path), err)

    def test_a_changed_searched_range(self):
        name = self.spec.parameters.searched[0].name
        low, high = self.spec.parameters.searched[0].range
        narrower = [low, high - 0.1 * (high - low)]

        def edit_spec(raw):
            raw["parameters"]["overrides"] = [{"name": name, "range": narrower}]

        def edit_posterior(document):
            document["summary"]["parameters"][0]["searched_range"] = narrower

        spec, region = self.variant("range", edit_spec, edit_posterior)
        err = self.refused(
            "--a-region", str(self.own(self.region)), "--b-region", str(region),
            "--b-spec", str(spec),
        )  # fmt: skip
        self.assertIn("searched parameters (name, scale, range) differ", err)
        self.assertIn(os.path.realpath(spec), err)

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
                    "--a-region", region, "--b-region", region,
                    f"--a-{option}", str(self.own(file)), f"--b-{option}", str(self.own(file)),
                )  # fmt: skip
                self.assertIn("give --a-benchmark and --b-benchmark", err)

    def test_a_benchmark_given_for_one_side_only(self):
        err = self.refused(
            "--a-region", str(self.own(self.region)), "--b-region", str(self.own(self.region)),
            "--a-benchmark", str(self.own(self.benchmark)),
        )  # fmt: skip
        self.assertIn("--a-benchmark and --b-benchmark", err)


def stand_in(suffix: str) -> SimpleNamespace:
    """What :func:`check_comparable` reads of one loaded side, of a calibration of one parameter."""
    searched = [SimpleNamespace(name="p", scale="log", range=(1.0, 2.0))]
    return SimpleNamespace(
        fit=SimpleNamespace(source=Path(f"fit-{suffix}.yaml"), identity="f"),
        spec=SimpleNamespace(
            source=Path(f"spec-{suffix}.yaml"), parameters=SimpleNamespace(searched=searched)
        ),
        files={
            "posterior": (Path(f"posterior-{suffix}.json"), "x"),
            "region.npz": (Path(f"region-{suffix}.npz"), "x"),
            "benchmark": (Path(f"benchmark-{suffix}.json"), "x"),
        },
        posterior={"sampled": ["p", "i"], "inert": {"name": "i"}},
        summary=SimpleNamespace(levels=(0.68, 0.9)),
        region_npz={"pairs": np.array([[0, 1]]), "grid_inside": np.ones((1, 2, 2))},
        benchmark={"score_rule": "rule"},
    )


def put(path: str, value):
    """A function setting the attribute or key at the dotted ``path`` of a stand-in side."""
    *head, last = path.split(".")

    def change(side):
        node = side
        for part in head:
            if part.isdigit():
                node = node[int(part)]
            else:
                node = node[part] if isinstance(node, dict) else getattr(node, part)
        if isinstance(node, dict):
            node[last] = value
        else:
            setattr(node, last, value)

    return change


class TestComparable(unittest.TestCase):
    """:func:`check_comparable` refuses two sides that differ in the one thing each case changes,
    naming both files, and accepts two that do not."""

    CASES = (
        ("fit definition identities", "fit-a.yaml", put("fit.identity", "g")),
        ("searched parameters", "spec-a.yaml", put("spec.parameters.searched.0.name", "q")),
        ("searched parameters", "spec-a.yaml", put("spec.parameters.searched.0.scale", "linear")),
        ("searched parameters", "spec-a.yaml", put("spec.parameters.searched.0.range", (1.0, 3.0))),
        ("sampled coordinates", "posterior-a.json", put("posterior.sampled", ["p", "j"])),
        ("sampled coordinates", "posterior-a.json", put("posterior.inert", {"name": "j"})),
        ("posterior levels", "posterior-a.json", put("summary.levels", (0.68, 0.95))),
        ("score rules", "benchmark-a.json", put("benchmark.score_rule", "other")),
        ("pair grids", "region-a.npz", put("region_npz.grid_inside", np.ones((1, 3, 3)))),
        ("pair grids", "region-a.npz", put("region_npz.pairs", np.array([[0, 2]]))),
    )

    def test_two_alike_sides_are_comparable(self):
        check_comparable(stand_in("a"), stand_in("b"))

    def test_each_difference_is_refused_naming_both_files(self):
        for what, file, change in self.CASES:
            with self.subTest(what=what, file=file):
                other = stand_in("b")
                change(other)
                with self.assertRaises(CompareError) as raised:
                    check_comparable(stand_in("a"), other)
                message = str(raised.exception)
                self.assertIn(what, message)
                self.assertIn(file, message)
                self.assertIn(file.replace("-a.", "-b."), message)

    def test_counts_that_are_not_non_negative_integers_are_refused(self):
        for bad in (-1.0, 0.5, math.nan):
            with self.subTest(bad=bad):
                side = stand_in("a")
                side.region_npz["grid_inside"][0, 0, 0] = bad
                with self.assertRaisesRegex(CompareError, "grid_inside"):
                    check_comparable(side, stand_in("b"))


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
