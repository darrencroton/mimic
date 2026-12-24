"""``trend`` (:mod:`mimic_bench.trend`): calibrations along the ``SubSteps`` axis set side by side,
each entry's posterior against a reference entry's, judging nothing.

The stored outputs are :class:`fixtures.ReportCase`'s, its store copied into one of this module's
own with a spec of its own naming it, so the regions added here do not change the report's store.
Three regions are sampled from the fixture's emulator with ``region --posterior`` (seed 1, beside
the fixture's own region of seed 0), conditioned at ``SubSteps`` 10, 14 and 20 (the range spec's).
The other regions are copies of the one at 14, rewritten by :func:`fixtures.replant_region` as
regions of other specs, of other ``SubSteps`` or with other draws: so each refusal's entry differs
from the first in the one field at fault.

* Known good: the three regions of one emulator, ordered by ``SubSteps``, with each entry's
  intervals the ones its ``posterior.json`` records, the reference's shift and distance 0 (the
  fixture's fit leaves the whole box plausible and its posteriors coincide, so the moved posterior
  below carries the non-zero distances); two
  specs held at ``SubSteps`` 10 and 20 (``substeps: {fixed: N}``), each with its own store and
  lineage, of a template stating numerics settings, through ``--region`` and ``--entry``.
* A moved posterior: seeded draws, normal about 0.5 with standard deviation 0.05 in every
  coordinate, independent per entry, one coordinate displaced by :data:`PLANTED` at one
  ``SubSteps``. A zero-width reference coordinate gives a null shift for every entry.
* An empty region and other usable columns raise their flags.
* The refusals, in one table, each exit 1 through ``cli.main`` and write nothing.
"""

import io
import json
import math
import os
import re
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.cli as cli  # noqa: E402
from common import module_tmp_path, tmp_path  # noqa: E402
from fixtures import NUMBER, ReportCase, replant_region  # noqa: E402
from mimic_bench.calibration_spec import load_calibration_spec  # noqa: E402
from mimic_bench.compare import split_half, wasserstein1  # noqa: E402
from mimic_bench.design import _from_unit  # noqa: E402
from mimic_bench.fit_definition import load_fit_definition  # noqa: E402
from mimic_bench.provenance import sha256_bytes  # noqa: E402
from mimic_bench.report_inputs import ReportError  # noqa: E402
from mimic_bench.trend import TrendError, trend_command, trend_markdown  # noqa: E402

_MINE: dict = {}
"""The extra attributes of :class:`TrendCase`, built by its first subclass and shared."""

STEPS = (10, 14, 20)
"""The ``SubSteps`` of the fixture's three sampled regions."""

PLANTED = -0.1
"""The displacement, in unit coordinates, of the moved posterior's coordinate."""

MOVED = 2
"""The searched coordinate the moved posterior displaces."""


def draws(spec, seed: int, steps: int = 200, walkers: int = 16) -> np.ndarray:
    """A seeded chain: every searched coordinate normal about 0.5 with standard deviation 0.05,
    the inert one uniform on [0, 1]."""
    rng = np.random.default_rng(seed)
    count = len(spec.parameters.searched)
    searched = rng.normal(0.5, 0.05, size=(steps, walkers, count)).clip(0.0, 1.0)
    return np.concatenate([searched, rng.uniform(0.0, 1.0, size=(steps, walkers, 1))], axis=2)


def tree(directory: Path) -> dict:
    """Every file under ``directory`` with its modification time."""
    return {
        str(path.relative_to(directory)): path.stat().st_mtime_ns
        for path in sorted(directory.rglob("*"))
    }


class TrendCase(ReportCase):
    """The report's stored outputs, copied, with the regions of the module docstring."""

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
        cls.home = module_tmp_path()
        cls.mine = cls.home / "store"
        shutil.copytree(cls.store, cls.mine)
        cls.raw = yaml.safe_load(cls.spec_path.read_text())
        cls.own_spec = cls.write_spec("spec.yaml", store=str(cls.mine))
        cls.sampled = {}
        for steps in STEPS:
            before = set(os.listdir(cls.mine / "regions"))
            cls.command(
                "region",
                "--spec",
                str(cls.own_spec),
                "--fit",
                str(cls.fit_path),
                "--emulator",
                cls.emulator,
                "--n",
                "256",
                "--posterior",
                "--ess",
                "20",
                "--min-draws",
                "400",
                "--max-steps",
                "60",
                "--seed",
                "1",
                "--substeps",
                str(steps),
            )
            [new] = set(os.listdir(cls.mine / "regions")) - before
            cls.sampled[steps] = cls.mine / "regions" / new

    @classmethod
    def write_spec(cls, name: str, **changes) -> Path:
        """A copy of the fixture's spec under this module's directory, with ``changes``."""
        path = cls.home / name
        path.write_text(yaml.safe_dump({**cls.raw, **changes}, sort_keys=False))
        return path

    @classmethod
    def replant(cls, name: str, spec_path: Path, steps: int, *, store: Path | None = None, **kw):
        """:func:`replant_region` of the region at 14 as a region of ``spec_path`` at ``steps``
        under ``store``'s ``regions/`` (this module's directory when None)."""
        spec = load_calibration_spec(spec_path, cls.root)
        fit = load_fit_definition(cls.fit_path, spec)
        region = {"settings": {**cls.settings(), "substeps": steps}, **kw.pop("region", {})}
        directory = (store / "regions" if store else cls.home / "regions") / name
        return replant_region(cls.sampled[14], directory, spec, fit, region=region, **kw)

    @classmethod
    def settings(cls) -> dict:
        return json.loads((cls.sampled[14] / "region.json").read_text())["settings"]

    @classmethod
    def trend(cls, out, *arguments, spec=None, reference=14):
        return cls.main(
            "trend",
            "--spec",
            str(spec or cls.own_spec),
            "--fit",
            str(cls.fit_path),
            *arguments,
            "--reference",
            str(reference),
            "--out",
            str(out),
        )

    @staticmethod
    def regions(*directories) -> list:
        return [a for directory in directories for a in ("--region", str(directory))]

    @staticmethod
    def document(out) -> dict:
        return json.loads((Path(out) / "trend.json").read_text())

    def written(self, out, *arguments, **options) -> dict:
        status, _, err = self.trend(out, *arguments, **options)
        self.assertEqual(status, 0, err)
        return self.document(out)


class TestThreeSubSteps(TrendCase):
    """The three regions of one emulator, reference 14."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.out = cls.home / "three"
        cls.before = tree(cls.mine)
        given = [cls.sampled[s] for s in (20, 10, 14)]
        cls.status, _, cls.stderr = cls.trend(cls.out, *cls.regions(*given))
        cls.after = tree(cls.mine)

    def setUp(self):
        self.assertEqual(self.status, 0, self.stderr)
        self.json = self.document(self.out)

    def test_it_writes_both_files_and_touches_no_store(self):
        self.assertEqual(sorted(os.listdir(self.out)), ["trend.json", "trend.md"])
        self.assertEqual(self.after, self.before)

    def test_the_entries_are_ordered_by_substeps_and_share_one_emulator(self):
        entries = self.json["entries"]
        self.assertEqual([e["substeps"] for e in entries], list(STEPS))
        self.assertEqual({e["emulator"] for e in entries}, {self.emulator})
        self.assertTrue(self.json["shared_emulator"])
        self.assertTrue(self.json["same_columns"])
        self.assertTrue(self.json["same_executable"])
        self.assertEqual(self.json["numerics"], [])
        self.assertEqual({e["empty_region"] for e in entries}, {False})
        self.assertEqual([e["region"] for e in entries], [str(self.sampled[s]) for s in STEPS])

    def test_each_entry_carries_its_spec_sha256_and_usable_columns(self):
        for entry in self.json["entries"]:
            directory = self.sampled[entry["substeps"]]
            region = json.loads((directory / "region.json").read_text())
            spec_bytes = Path(entry["spec"]["file"]).read_bytes()
            self.assertEqual(entry["spec"]["sha256"], sha256_bytes(spec_bytes))
            columns = region["masked_columns"]["columns"]
            self.assertEqual(
                entry["usable_columns"], [[c["statistic"], c["label"]] for c in columns]
            )

    def test_each_entrys_intervals_are_those_its_posterior_records(self):
        names = [p.name for p in self.spec.parameters.searched]
        self.assertEqual([p["name"] for p in self.json["parameters"]], names)
        for d, parameter in enumerate(self.json["parameters"]):
            for row in parameter["entries"]:
                directory = self.sampled[row["substeps"]]
                posterior = json.loads((directory / "posterior.json").read_text())
                recorded = posterior["summary"]["parameters"][d]
                self.assertEqual(recorded["name"], parameter["name"])
                self.assertEqual(
                    row["intervals"],
                    [
                        {"level": i["level"], "physical": i["physical"]}
                        for i in recorded["intervals"]
                    ],
                )
                region = json.loads((directory / "region.json").read_text())
                box = region["bounding_box"][parameter["name"]]["physical"]
                self.assertEqual(row["non_implausible"], box)

    def test_the_reference_has_shift_and_distance_0(self):
        for parameter in self.json["parameters"]:
            [reference] = [r for r in parameter["entries"] if r["substeps"] == 14]
            self.assertEqual(reference["wasserstein1"], 0.0)
            self.assertEqual(reference["median_shift_in_reference_widths"], 0.0)
            self.assertEqual(
                reference["split_half_wasserstein1"], reference["split_half_wasserstein1_reference"]
            )

    def test_each_entrys_input_files_are_listed_with_their_sha256(self):
        files = self.json["files"]
        tags = "spec template ranges fit region region.npz posterior draws".split()
        self.assertEqual(set(files), {f"ss{s}.{t}" for s in STEPS for t in tags})
        for recorded in files.values():
            data = Path(recorded["file"]).read_bytes()
            self.assertEqual(sha256_bytes(data), recorded["sha256"])

    def test_the_markdown_opens_with_the_flags_and_note_and_holds_no_number_the_json_lacks(self):
        markdown = (self.out / "trend.md").read_text()
        head = markdown.split("## Entries")[0]
        self.assertIn("Shared emulator: yes", head)
        self.assertIn("Same usable columns: yes", head)
        self.assertIn("Same executable: yes", head)
        self.assertIn("Numerics settings the template states: none", head)
        self.assertIn(self.json["note"], head)

        def text(value):
            return str(value) if isinstance(value, int) else f"{value:.6g}"

        held = set()

        def collect(node):
            if isinstance(node, dict):
                for key, value in node.items():
                    if key != "format_version":
                        collect(value)
            elif isinstance(node, list):
                for value in node:
                    collect(value)
            elif isinstance(node, (int, float)) and not isinstance(node, bool):
                held.add(text(node))

        collect(self.json)
        written = [m.group(0) for m in NUMBER.finditer(re.sub(r"`[^`]*`", " ", markdown))]
        self.assertTrue(written)
        self.assertEqual([n for n in written if n not in held], [])
        row = self.json["parameters"][0]["entries"][0]
        sample = (
            row["wasserstein1"],
            row["median_shift_in_reference_widths"],
            row["intervals"][0]["physical"][0],
            self.json["entries"][2]["convergence"]["lowest_ess"],
            self.json["entries"][0]["volume"]["fraction"],
        )
        for value in sample:
            self.assertIn(text(value), written, value)


class TestMarkdownLevels(TrendCase):
    def test_each_interval_sits_under_its_own_level_whatever_its_row_order(self):
        """One entry's interval rows reversed: every cell is still under its level's heading."""
        given = self.regions(*(self.sampled[s] for s in STEPS))
        document = self.written(tmp_path(self) / "trend", *given)
        parameter = document["parameters"][0]
        parameter["entries"][1]["intervals"].reverse()
        lines = trend_markdown(document).splitlines()
        start = lines.index(next(line for line in lines if parameter["name"] in line))
        header = [cell.strip() for cell in lines[start + 2].strip("|").split("|")]
        numbers = {
            "median": "median",
            "median shift (reference widths)": "median_shift_in_reference_widths",
            "Wasserstein-1": "wasserstein1",
            "split-half Wasserstein-1": "split_half_wasserstein1",
            "reference's split-half Wasserstein-1": "split_half_wasserstein1_reference",
        }
        for k, row in enumerate(parameter["entries"]):
            cells = [cell.strip() for cell in lines[start + 4 + k].strip("|").split("|")]
            self.assertEqual(cells[0], str(row["substeps"]))
            for interval in row["intervals"]:
                column = header.index(f"{interval['level']:.6g} interval")
                low, high = interval["physical"]
                self.assertEqual(cells[column], f"{low:.6g} to {high:.6g}")
            for heading, key in numbers.items():
                self.assertEqual(cells[header.index(heading)], f"{row[key]:.6g}", heading)
            low, high = row["non_implausible"]
            self.assertEqual(cells[header.index("non-implausible")], f"{low:.6g} to {high:.6g}")

    def test_a_level_a_row_lacks_is_n_a_and_one_only_a_later_row_has_is_shown(self):
        """The first row without its 0.9 interval and the second with an extra 0.5 one: the table
        has a column for every level any row records, n/a where a row has none, and no error."""
        given = self.regions(*(self.sampled[s] for s in STEPS))
        document = self.written(tmp_path(self) / "trend", *given)
        parameter = document["parameters"][0]
        first, second, third = parameter["entries"]
        first["intervals"] = [i for i in first["intervals"] if i["level"] != 0.9]
        second["intervals"].append({"level": 0.5, "physical": [1.25, 2.5]})
        lines = trend_markdown(document).splitlines()
        start = lines.index(next(line for line in lines if parameter["name"] in line))
        header = [cell.strip() for cell in lines[start + 2].strip("|").split("|")]
        cells = [
            [cell.strip() for cell in lines[start + 4 + k].strip("|").split("|")] for k in range(3)
        ]
        self.assertEqual(cells[0][header.index("0.9 interval")], "n/a")
        self.assertEqual(cells[1][header.index("0.5 interval")], "1.25 to 2.5")
        for row in (cells[0], cells[2]):
            self.assertEqual(row[header.index("0.5 interval")], "n/a")
        low, high = [i["physical"] for i in third["intervals"] if i["level"] == 0.9][0]
        self.assertEqual(cells[2][header.index("0.9 interval")], f"{low:.6g} to {high:.6g}")


class TestFixedSpecs(TrendCase):
    """Two specs held at SubSteps 10 and 20, each with its own store and a region of another
    emulator, through ``--region`` and ``--entry``; their template states three numerics settings
    in another order than the spec lists them."""

    @staticmethod
    def lineage(store: Path, origin: str) -> None:
        """Write ``store``'s lineage, its one member the origin ``origin``."""
        member = {"sha256": origin, "role": "origin", "utc": "2026-01-01T00:00:00Z"}
        (store / "lineage.json").write_text(json.dumps({"format_version": 1, "members": [member]}))

    def test_two_held_specs_give_two_entries_each_with_its_own_stores_provenance(self):
        """With a lineage in the first store only, ``same_executable`` is null; with one in each,
        true when they name one origin and false when they name two; each entry's executable is
        its own store's origin."""
        template = f"models/{self.raw['model']}/input/trend-numerics.yaml"
        text = (self.root / self.raw["template"]).read_text()
        numerics = "MaxDynamicSubsteps: 40\nTimestepScheme: dynamic\nMinDynamicSubsteps: 2\n"
        (self.root / template).write_text(text + numerics)
        stores, specs, regions = {}, {}, {}
        for steps, emulator in ((10, "a" * 64), (20, "b" * 64)):
            stores[steps] = self.home / f"fixed-store-{steps}"
            (stores[steps] / "regions").mkdir(parents=True, exist_ok=True)
            specs[steps] = self.write_spec(
                f"fixed-{steps}.yaml",
                store=str(stores[steps]),
                substeps={"fixed": steps},
                template=template,
            )
            regions[steps] = self.replant(
                f"fixed-{steps}",
                specs[steps],
                steps,
                store=stores[steps],
                region={"emulator": emulator, "conditioned": {}},
            )
        arguments = ["--region", str(regions[10]), "--entry", str(specs[20]), str(regions[20])]
        self.lineage(stores[10], "c" * 64)
        document = self.written(tmp_path(self) / "one", *arguments, spec=specs[10], reference=10)
        self.assertIsNone(document["same_executable"])
        self.assertEqual([e["executable"] for e in document["entries"]], ["c" * 64, None])
        self.lineage(stores[20], "c" * 64)
        document = self.written(tmp_path(self) / "same", *arguments, spec=specs[10], reference=10)
        self.assertIs(document["same_executable"], True)
        self.lineage(stores[20], "d" * 64)
        before = {s: tree(stores[s]) for s in stores}
        out = tmp_path(self) / "trend"
        document = self.written(out, *arguments, spec=specs[10], reference=10)
        self.assertEqual([e["substeps"] for e in document["entries"]], [10, 20])
        self.assertEqual(
            [e["spec"]["file"] for e in document["entries"]], [str(specs[10]), str(specs[20])]
        )
        self.assertFalse(document["shared_emulator"])
        self.assertFalse(document["same_executable"])
        self.assertEqual([e["executable"] for e in document["entries"]], ["c" * 64, "d" * 64])
        self.assertEqual(
            document["numerics"],
            [
                {"key": "TimestepScheme", "value": "dynamic"},
                {"key": "MinDynamicSubsteps", "value": 2},
                {"key": "MaxDynamicSubsteps", "value": 40},
            ],
        )
        self.assertEqual({s: tree(stores[s]) for s in stores}, before)
        lines = (out / "trend.md").read_text().splitlines()
        self.assertIn("- Same executable: no", lines)
        [numerics] = [line for line in lines if line.startswith("- Numerics")]
        self.assertTrue(
            numerics.endswith(
                ": `TimestepScheme` `dynamic`; `MinDynamicSubsteps` 2; `MaxDynamicSubsteps` 40"
            ),
            numerics,
        )
        start = lines.index("## Entries")
        header = [cell.strip() for cell in lines[start + 2].strip("|").split("|")]
        shown = [
            lines[start + 4 + k].strip("|").split("|")[header.index("executable")].strip()
            for k in range(2)
        ]
        self.assertEqual(shown, ["`cccccccccccc`", "`dddddddddddd`"])


class TestMovedPosterior(TrendCase):
    """Seeded draws, one coordinate displaced by :data:`PLANTED` at SubSteps 20, reference 14."""

    def test_the_planted_shift_is_found_and_stands_out_of_the_noise(self):
        chains = {steps: draws(self.spec, seed=100 + steps) for steps in STEPS}
        chains[20][:, :, MOVED] += PLANTED
        given = [
            self.replant(f"moved-{steps}", self.own_spec, steps, chain=chains[steps])
            for steps in STEPS
        ]
        document = self.written(tmp_path(self) / "trend", *self.regions(*given))
        reference_width = None
        posterior = json.loads((given[1] / "posterior.json").read_text())
        for interval in posterior["summary"]["parameters"][MOVED]["intervals"]:
            if interval["level"] == 0.68:
                reference_width = interval["width_fraction_of_searched_range"]
        planted = PLANTED / reference_width
        for d, parameter in enumerate(document["parameters"]):
            for row in parameter["entries"]:
                noise = max(
                    row["split_half_wasserstein1"], row["split_half_wasserstein1_reference"]
                )
                if d == MOVED and row["substeps"] == 20:
                    shift = row["median_shift_in_reference_widths"]
                    self.assertLess(shift, 0.0)
                    self.assertLessEqual(abs(shift - planted), 0.1 * abs(planted))
                    self.assertGreaterEqual(row["wasserstein1"], 10 * noise)
                else:
                    self.assertLessEqual(row["wasserstein1"], 3 * noise, (d, row["substeps"]))

    def test_each_row_carries_its_own_entrys_values(self):
        """Entries of other draws, bounding boxes, volumes, validation statuses and convergence:
        each entry's volume, validation status and convergence are its own files'; each row's
        intervals are its own posterior's, its median that of its own stored draws in physical
        units, its non-implausible range its own region's, its split-half distances those of its
        own chain and of the reference's, and its distance that of its own chain from the
        reference's."""
        parameters = self.spec.parameters.searched
        source = json.loads((self.sampled[14] / "region.json").read_text())
        convergence = json.loads((self.sampled[14] / "posterior.json").read_text())["convergence"]
        statuses = {10: "passed", 14: "not judged", 20: "overridden"}
        given = {}
        for steps in STEPS:
            unit = [steps / 100, 1 - steps / 100]
            box = {
                p.name: {"unit": unit, "physical": [_from_unit(u, p.range, p.scale) for u in unit]}
                for p in parameters
            }
            volume = {**source["volume"], "fraction": steps / 100, "interval": [0.0, steps / 50]}
            ess = [{**entry, "ess": entry["ess"] + steps} for entry in convergence["parameters"]]
            given[steps] = self.replant(
                f"own-{steps}",
                self.own_spec,
                steps,
                chain=draws(self.spec, seed=300 + steps),
                region={
                    "bounding_box": box,
                    "volume": volume,
                    "validation": {"status": statuses[steps], "records": []},
                },
                posterior={
                    "convergence": {**convergence, "converged": steps != 14, "parameters": ess}
                },
            )
        document = self.written(tmp_path(self) / "trend", *self.regions(*given.values()))
        for entry in document["entries"]:
            directory = given[entry["substeps"]]
            region = json.loads((directory / "region.json").read_text())
            recorded = json.loads((directory / "posterior.json").read_text())["convergence"]
            self.assertEqual(entry["volume"]["fraction"], region["volume"]["fraction"])
            self.assertEqual(entry["volume"]["interval"], region["volume"]["interval"])
            self.assertEqual(entry["validation_status"], region["validation"]["status"])
            self.assertEqual(entry["convergence"]["converged"], recorded["converged"])
            lowest = min(e["ess"] for e in recorded["parameters"])
            self.assertEqual(entry["convergence"]["lowest_ess"], lowest)
        for key in ("volume", "validation_status", "convergence"):
            values = {json.dumps(e[key], sort_keys=True) for e in document["entries"]}
            self.assertEqual(len(values), len(STEPS), key)
        chains = {
            steps: np.load(directory / "posterior-draws.npz")["chain"]
            for steps, directory in given.items()
        }
        for d, (parameter, row_of) in enumerate(
            zip(parameters, document["parameters"], strict=True)
        ):
            medians = set()
            for row in row_of["entries"]:
                directory = given[row["substeps"]]
                recorded = json.loads((directory / "posterior.json").read_text())["summary"]
                intervals = recorded["parameters"][d]["intervals"]
                self.assertEqual(
                    row["intervals"],
                    [{"level": i["level"], "physical": i["physical"]} for i in intervals],
                )
                column = chains[row["substeps"]][:, :, d]
                median = _from_unit(float(np.median(column)), parameter.range, parameter.scale)
                self.assertEqual(row["median"], median)
                self.assertEqual(row["split_half_wasserstein1"], split_half(column))
                self.assertEqual(
                    row["split_half_wasserstein1_reference"], split_half(chains[14][:, :, d])
                )
                self.assertEqual(
                    row["wasserstein1"], wasserstein1(column.ravel(), chains[14][:, :, d].ravel())
                )
                medians.add(median)
                region = json.loads((directory / "region.json").read_text())
                self.assertEqual(
                    row["non_implausible"], region["bounding_box"][parameter.name]["physical"]
                )
            self.assertEqual(len(medians), len(STEPS), parameter.name)
            self.assertEqual(
                len({tuple(r["non_implausible"]) for r in row_of["entries"]}), len(STEPS)
            )

    def test_intervals_and_the_shift_width_come_from_the_summary_the_median_from_the_draws(self):
        """The reference's recorded 68% interval of the moved coordinate is made twice as wide as
        its stored draws give: the intervals shown and the width the shift is measured in are the
        recorded ones, the medians those of the draws."""
        chains = {steps: draws(self.spec, seed=400 + steps) for steps in STEPS}
        chains[20][:, :, MOVED] += PLANTED
        given = {
            steps: self.replant(f"summary-{steps}", self.own_spec, steps, chain=chains[steps])
            for steps in STEPS
        }
        parameter = self.spec.parameters.searched[MOVED]
        path = given[14] / "posterior.json"
        posterior = json.loads(path.read_text())
        [interval] = [
            i for i in posterior["summary"]["parameters"][MOVED]["intervals"] if i["level"] == 0.68
        ]
        low, high = interval["unit"]
        width = 2 * (high - low)
        unit = [(low + high) / 2 - width / 2, (low + high) / 2 + width / 2]
        physical = [_from_unit(u, parameter.range, parameter.scale) for u in unit]
        interval.update(unit=unit, physical=physical, width_fraction_of_searched_range=width)
        log = parameter.scale == "log"
        interval["scale_coordinate"] = [math.log10(v) if log else v for v in physical]
        path.write_text(json.dumps(posterior, indent=2) + "\n")
        drawn = np.quantile(chains[14][:, :, MOVED], [0.16, 0.84])
        self.assertGreater(width, 1.5 * (drawn[1] - drawn[0]))  # the summary is not the draws'
        document = self.written(tmp_path(self) / "trend", *self.regions(*given.values()))
        rows = {r["substeps"]: r for r in document["parameters"][MOVED]["entries"]}
        shown = [i["physical"] for i in rows[14]["intervals"] if i["level"] == 0.68]
        self.assertEqual(shown, [physical])
        median = {s: float(np.median(chains[s][:, :, MOVED])) for s in STEPS}
        self.assertEqual(
            rows[20]["median"], _from_unit(median[20], parameter.range, parameter.scale)
        )
        self.assertEqual(
            rows[20]["median_shift_in_reference_widths"],
            (median[20] - median[14]) / (unit[1] - unit[0]),
        )

    def test_a_zero_width_reference_gives_every_entry_a_null_shift(self):
        chains = {steps: draws(self.spec, seed=200 + steps) for steps in STEPS}
        chains[14][:, :, 0] = 0.5
        given = [
            self.replant(f"flat-{steps}", self.own_spec, steps, chain=chains[steps])
            for steps in STEPS
        ]
        document = self.written(tmp_path(self) / "trend", *self.regions(*given))
        first, *others = document["parameters"]
        self.assertEqual({r["median_shift_in_reference_widths"] for r in first["entries"]}, {None})
        for parameter in others:
            [reference] = [r for r in parameter["entries"] if r["substeps"] == 14]
            self.assertEqual(reference["median_shift_in_reference_widths"], 0.0)


class TestFlags(TrendCase):
    def test_an_empty_region_and_other_usable_columns_raise_their_flags(self):
        region = json.loads((self.sampled[14] / "region.json").read_text())
        masked = region["masked_columns"]
        fewer = {**masked, "columns": masked["columns"][:1], "usable": 1}
        given = [
            self.replant(
                "empty-10",
                self.own_spec,
                10,
                region={"ranges": None, "bounding_box": None},
                posterior={"region_empty": True},
            ),
            self.sampled[14],
            self.replant("fewer-20", self.own_spec, 20, region={"masked_columns": fewer}),
        ]
        document = self.written(tmp_path(self) / "trend", *self.regions(*given))
        self.assertEqual([e["empty_region"] for e in document["entries"]], [True, False, False])
        self.assertFalse(document["same_columns"])
        self.assertTrue(document["shared_emulator"])
        self.assertEqual(
            {r["non_implausible"] for p in document["parameters"] for r in p["entries"][:1]},
            {None},
        )


class TestRefusals(TrendCase):
    """Each refusal: its class, the field its message starts with, exit 1, nothing written."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        root, raw = cls.root, cls.raw
        template = yaml.safe_load((root / raw["template"]).read_text())

        def package(model: str, simulation: str, name: str) -> str:
            """A template copy naming ``model`` and ``simulation`` (with each's metadata)."""
            if model != raw["model"]:
                ranges = root / "models" / raw["model"] / "parameter_ranges.yaml"
                (root / "models" / model / "input").mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ranges, root / "models" / model / "parameter_ranges.yaml")
            if simulation != raw["simulation"]:
                info = root / "simulations" / raw["simulation"] / "simulation_info.yaml"
                (root / "simulations" / simulation).mkdir(parents=True, exist_ok=True)
                shutil.copyfile(info, root / "simulations" / simulation / "simulation_info.yaml")
            relative = f"models/{model}/input/{name}"
            changed = {
                **template,
                "model": {**template["model"], "name": model},
                "simulation": {**template["simulation"], "name": simulation},
            }
            (root / relative).write_text(yaml.safe_dump(changed, sort_keys=False))
            return relative

        dynamic = f"models/{raw['model']}/input/trend-dynamic.yaml"
        text = (root / raw["template"]).read_text()
        (root / dynamic).write_text(text + "TimestepScheme: dynamic\n")
        smf = raw["statistics"][0]
        other_target = {**smf["target"], "comparison_window": [0.0, 0.3]}  # the observed values
        searched = cls.spec.parameters.searched
        overrides = [{"name": searched[0].name, "range": [0.02, 0.2]}]
        # Two log-scaled parameters, each one's template value inside the other's range, with
        # their ranges swapped: the same scales and ranges, each under the other's name.
        first, second = searched[3:5]
        assert searched[0].scale == first.scale == second.scale == "log"
        swapped = [
            {"name": first.name, "range": list(second.range)},
            {"name": second.name, "range": list(first.range)},
        ]
        rescaled = [{"name": searched[0].name, "scale": "linear"}]
        own = str(cls.mine)
        variants = {
            "model": dict(
                model="trendmodel", template=package("trendmodel", raw["simulation"], "t.yaml")
            ),
            "simulation": dict(
                simulation="trend-simulation",
                template=package(raw["model"], "trend-simulation", "t-sim.yaml"),
            ),
            "box": dict(box={"first_file": 0, "last_file": 2}),
            "fit identity": dict(
                statistics=[{**smf, "target": other_target}, raw["statistics"][1]]
            ),
            "reducer-set identity": dict(
                statistics=[*raw["statistics"], {**smf, "name": "smf_z0_twice"}]
            ),
            "searched parameters": dict(parameters={**raw["parameters"], "overrides": overrides}),
            "searched parameters (swapped ranges)": dict(
                parameters={**raw["parameters"], "overrides": swapped}
            ),
            "searched parameters (scale)": dict(
                parameters={**raw["parameters"], "overrides": rescaled}
            ),
            "template SHA-256": dict(template=dynamic),
        }
        cls.entries = {}
        for k, (field, changes) in enumerate(variants.items()):
            spec_path = cls.write_spec(f"entry-{k}.yaml", store=own, **changes)
            cls.entries[field] = (spec_path, cls.replant(f"entry-{k}", spec_path, 20))
        cls.entries["posterior levels"] = (
            cls.own_spec,
            cls.replant("levels", cls.own_spec, 20, levels=[0.68, 0.9]),
        )
        cls.zero = cls.replant("zero", cls.own_spec, 0)
        cls.no_posterior = cls.home / "bare-14"
        shutil.copytree(cls.sampled[14], cls.no_posterior)
        (cls.no_posterior / "posterior.json").unlink()
        cls.other_store = cls.home / "other-store"
        (cls.other_store / "regions").mkdir(parents=True)
        cls.other_spec = cls.write_spec(
            "other-store.yaml", store=str(cls.other_store), substeps={"fixed": 20}
        )
        cls.other_region = cls.replant("other-20", cls.other_spec, 20, store=cls.other_store)
        cls.rows = cls.table()

    @classmethod
    def table(cls) -> list:
        """``(name, regions, entries, reference, error class, field, out)``; ``out`` None for a
        fresh directory."""
        ten, fourteen = cls.sampled[10], cls.sampled[14]
        rows = [
            ("one entry", [fourteen], [], 14, TrendError, "entries", None),
            ("SubSteps 0", [fourteen, cls.zero], [], 14, TrendError, "settings.substeps", None),
            ("SubSteps twice", [fourteen, fourteen], [], 14, TrendError, "settings.substeps", None),
            ("no such reference", [ten, fourteen], [], 20, TrendError, "--reference", None),
            (
                "missing posterior",
                [ten, cls.no_posterior],
                [],
                10,
                ReportError,
                "posterior.json",
                None,
            ),
            (
                "out in the second entry's store",
                [fourteen],
                [(cls.other_spec, cls.other_region)],
                14,
                ReportError,
                str(cls.other_store.resolve()),
                cls.other_store / "trend",
            ),
        ]
        for name, entry in cls.entries.items():
            field = name.split(" (")[0]
            rows.append((name, [fourteen], [entry], 14, TrendError, field, None))
        third = cls.entries["model"]
        rows.append(
            ("a third entry at fault", [ten, fourteen], [third], 14, TrendError, "model", None)
        )
        return rows

    def test_every_refusal_names_its_cause_exits_1_and_writes_nothing(self):
        fields = {row[5] for row in self.rows if row[4] is TrendError}
        self.assertEqual(
            fields,
            {
                "entries",
                "settings.substeps",
                "--reference",
                "model",
                "simulation",
                "box",
                "fit identity",
                "reducer-set identity",
                "searched parameters",
                "posterior levels",
                "template SHA-256",
            },
        )
        for name, regions, entries, reference, error, field, out in self.rows:
            with self.subTest(name):
                out = out or tmp_path(self) / "trend"
                with self.assertRaises(error) as raised:
                    trend_command(
                        self.own_spec,
                        self.root,
                        self.fit_path,
                        regions=regions,
                        entries=entries,
                        reference=reference,
                        out=out,
                        report=lambda _: None,
                    )
                self.assertIs(type(raised.exception), error)
                message = str(raised.exception)
                if error is TrendError:
                    self.assertEqual(message.split(":")[0], field)
                else:
                    self.assertIn(field, message)
                self.assertFalse(out.exists())
                arguments = [a for r in regions for a in ("--region", str(r))]
                arguments += [str(a) for spec, r in entries for a in ("--entry", spec, r)]
                status, _, err = self.trend(out, *arguments, reference=reference)
                self.assertEqual(status, 1, err)
                self.assertIn(message, err)
                self.assertFalse(out.exists())

    def test_entries_without_a_region_of_the_spec_are_a_usage_mistake(self):
        """``--spec`` names the ``--region`` entries, so at least one is required: two ``--entry``
        pairs alone exit 2 through ``cli.main`` and write nothing."""
        out = tmp_path(self) / "trend"
        entry = (str(self.other_spec), str(self.other_region))
        level = tuple(map(str, self.entries["posterior levels"]))
        argv = [
            "trend",
            "--spec",
            str(self.own_spec),
            "--fit",
            str(self.fit_path),
            "--entry",
            *entry,
            "--entry",
            *level,
            "--reference",
            "20",
            "--out",
            str(out),
        ]
        with mock.patch("sys.stderr", io.StringIO()) as stderr:
            with self.assertRaises(SystemExit) as raised:
                cli.main(argv)
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("--region", stderr.getvalue())
        self.assertFalse(out.exists())

    def test_the_template_entry_differs_only_in_its_timestep_scheme(self):
        spec_path, _ = self.entries["template SHA-256"]
        spec = load_calibration_spec(spec_path, self.root)
        mine = load_calibration_spec(self.own_spec, self.root)
        own = mine.template.read_text().splitlines()
        other = spec.template.read_text().splitlines()
        self.assertEqual(other, [*own, "TimestepScheme: dynamic"])


if __name__ == "__main__":
    unittest.main()
