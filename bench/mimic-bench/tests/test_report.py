"""The report (:mod:`mimic_bench.report`): ``report.md``, its figures and ``report.json`` written
from a calibration's stored outputs only, every number traced to its file, mismatched inputs
refused.

The stored outputs are made once, by the commands that write them, on a fake Mimic root
(:func:`common.fake_mimic_root`) carrying the test spec ``tests/specs/mini-store-test.yaml`` on
tree files 0-3 (so a confirmation can run on 0-7), with ``sfrd`` held back and its snapshot 63
matched to two table rows (rows 0 and 1 of Driver et al.'s table, inside a window [0, 0.14]), and
a fixture ``models/sage16/parameter_ranges.yaml`` whose descriptions and reasons are rewritten to
text only this test writes (:data:`FIXTURE_DESCRIPTION`, :data:`FIXTURE_REASON`):

* a training set of 16 fake runs and an emulator fitted to it (``emulate``);
* a fit definition on ``smf_z0`` (two bins, sigma_disc 100, so the whole box is
  non-implausible) and ``region --posterior`` (n 256, a short chain);
* ``sensitivity`` of the emulator (n 64, 2 draws);
* ``benchmark`` (three searches of 2 particles and 1 batch, each polishing one start for one
  iteration: a ``benchmark.json`` of format 3), ``check`` of its best run against a check
  definition of the held-back ``sfrd`` (snapshots 63 and 58: three points, snapshot 63's two rows
  each its own point) and ``confirm`` of it on files 0-7.

The report is then written once with every input and read back; the known-good controls compare
its numbers, at stated places, with the values the fixture files hold (formatted as the report
formats them); the tracing controls apply the Campaign Manager's ruling on the citation form (every
number followed by a tag, every tag resolved by the Sources table, every listed file present at
its path from the store with its recorded SHA-256, no listed file uncited, tags unique).
"""

import contextlib
import hashlib
import io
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

import mimic_bench.benchmark as benchmark_module  # noqa: E402
import mimic_bench.benchmark_base as base_module  # noqa: E402
import mimic_bench.check as check_module  # noqa: E402
import mimic_bench.cli as cli  # noqa: E402
import mimic_bench.confirm as confirm_module  # noqa: E402
import mimic_bench.posterior as posterior_module  # noqa: E402
import mimic_bench.report as report_module  # noqa: E402
from common import (  # noqa: E402
    FAKE_MIMIC_RUNS,
    fake_calibration_mimic_script,
    fake_mimic_root,
    in_process_mimic,
    module_tmp_path,
    run_named_set,
    tmp_path,
    write_proposed_design,
)
from mimic_bench.calibration_spec import load_calibration_spec  # noqa: E402
from mimic_bench.fit_definition import load_fit_definition  # noqa: E402
from mimic_bench.multi_emulator import emulate_command  # noqa: E402
from mimic_bench.report import (  # noqa: E402
    NOT_FINITE,
    _format,
    corner_figure,
    heldback_figure,
    shipped_cdf,
)
from mimic_bench.store_files import LOCK_NAME, StoreLock  # noqa: E402
from test_store import raw_mini_spec  # noqa: E402

FIXTURE_DESCRIPTION = "fixture description of {name}"
FIXTURE_REASON = "fixture reason for {name}, from the test's own ranges file"

SAVED_EMULATOR = re.compile(r"emulator ([0-9a-f]{64}) \(")

TAG = re.compile(r"\[([a-z][a-z0-9.-]*)\]")

NUMBER = re.compile(r"(?<![\w.\-+])[-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:e[-+]?\d+)?")
"""A number as the report writes one (``_format``: an integer, or ``%.6g``)."""


def fit_of(sigma_disc: float = 100.0) -> dict:
    return {
        "name": "report fit",
        "statistics": [
            {
                "name": "smf_z0",
                "weight": 1,
                "sigma_disc": sigma_disc,
                "error_model": {"kind": "table_linear", "column": "sigma_phi"},
                "mask": {"centres": [9.55, 10.05]},
            }
        ],
        "implausibility_cut": 3,
    }


CHECK = {
    "name": "report check",
    "statistics": [
        {
            "name": "sfrd",
            "sigma_disc": 0,
            "error_model": {
                "kind": "table_sum",
                "columns": ["err_sum_1", "err_sum_2", "err_sum_3"],
            },
            "mask": {"snapshots": [63, 58]},
        }
    ],
}


def untraced(markdown: str, free_text=()) -> list[str]:
    """Every number in ``markdown`` outside code spans and ``free_text`` (the parameters'
    descriptions and reasons) that no tag follows: what the ruling forbids."""
    text = re.sub(r"`[^`]*`", " ", markdown)
    for phrase in free_text:
        text = text.replace(phrase, " ")
    found = []
    for match in NUMBER.finditer(text):
        if not re.match(r" \[[a-z][a-z0-9.-]*\]", text[match.end() :]):
            context = text[max(0, match.start() - 30) : match.end() + 30].replace("\n", " ")
            found.append(f"{match.group(0)!r} in {context!r}")
    return found


def sources_of(markdown: str) -> dict:
    """The Sources table: tag -> (relative path, SHA-256)."""
    section = markdown.split("## Sources", 1)[1].split("\n## ", 1)[0]
    rows = re.findall(
        r"^\| \[([a-z][a-z0-9.-]*)\] \| `([^`]*)` \| `([0-9a-f]{64})` \|", section, re.MULTILINE
    )
    return {tag: (path, digest) for tag, path, digest in rows}, len(rows)


def cell(value, tag: str) -> str:
    """A number as the report cites it."""
    return f"{_format(value)} [{tag}]"


_BUILT: dict = {}
"""The fixture's attributes, built by the first :class:`ReportCase` subclass and shared."""


class ReportCase(unittest.TestCase):
    """The stored outputs of the module docstring, made once per module, and the report of them
    all."""

    @classmethod
    def setUpClass(cls):
        if not _BUILT:
            before = set(vars(cls))
            with in_process_mimic():
                cls.build()
            _BUILT.update({k: v for k, v in vars(cls).items() if k not in before})
        for name, value in _BUILT.items():
            setattr(cls, name, value)

    @classmethod
    def build(cls):
        cls.base = module_tmp_path()
        raw = raw_mini_spec()
        raw["store"] = str(cls.base / "store")
        raw["box"] = {"first_file": 0, "last_file": 3}
        sfrd = raw["statistics"][1]
        sfrd["held_back"] = True
        sfrd["target"]["matches"][0] = {"snapshot": 63, "rows": [0, 1], "window": [0.0, 0.14]}
        cls.spec_path = cls.base / "spec.yaml"
        cls.spec_path.write_text(yaml.safe_dump(raw, sort_keys=False))
        cls.root = fake_mimic_root(
            cls.base, fake_calibration_mimic_script(), calibration_spec=cls.spec_path
        )
        ranges_path = cls.root / "models" / "sage16" / "parameter_ranges.yaml"
        ranges = yaml.safe_load(ranges_path.read_text())
        for entry in ranges["parameters"]:
            entry["description"] = FIXTURE_DESCRIPTION.format(name=entry["name"])
            entry["reason"] = FIXTURE_REASON.format(name=entry["name"])
        ranges_path.write_text(yaml.safe_dump(ranges, sort_keys=False))
        cls.spec = spec = load_calibration_spec(cls.spec_path, cls.root)
        cls.store = spec.store
        rng = np.random.default_rng(3)
        write_proposed_design(
            spec, "train", [[*rng.random(13).tolist(), u] for u in rng.random(16)]
        )
        assert run_named_set(spec, "train", workers=4, report=lambda _: None).status == 0
        lines = []
        assert (
            emulate_command(cls.spec_path, cls.root, ["train"], restarts=0, report=lines.append)
            == 0
        ), lines
        cls.emulator = next(m.group(1) for m in map(SAVED_EMULATOR.match, lines) if m)
        cls.fit_path = cls.base / "fit.yaml"
        cls.fit_path.write_text(yaml.safe_dump(fit_of(), sort_keys=False))
        cls.other_fit_path = cls.base / "other-fit.yaml"
        cls.other_fit_path.write_text(yaml.safe_dump(fit_of(50.0), sort_keys=False))
        check_path = cls.base / "check.yaml"
        check_path.write_text(yaml.safe_dump(CHECK, sort_keys=False))
        spec_fit = ["--spec", str(cls.spec_path), "--fit", str(cls.fit_path)]
        cls.command(
            "region",
            *spec_fit,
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
        )
        cls.command(
            "sensitivity",
            "--spec",
            str(cls.spec_path),
            "--emulator",
            cls.emulator,
            "--n",
            "64",
            "--draws",
            "2",
        )
        [cls.region] = sorted((cls.store / "regions").iterdir())
        cls.command(
            "benchmark",
            *spec_fit,
            "--emulator",
            cls.emulator,
            "--region",
            str(cls.region),
            "--size",
            "2",
            "--generations",
            "1",
            "--starts",
            "1",
            "--polish-max-iterations",
            "1",
            "--workers",
            "4",
        )
        [cls.benchmark] = sorted((cls.store / "benchmarks").glob("*/benchmark.json"))
        cls.command(
            "check",
            "--spec",
            str(cls.spec_path),
            "--check",
            str(check_path),
            "--benchmark",
            str(cls.benchmark),
        )
        cls.command(
            "confirm",
            "--spec",
            str(cls.spec_path),
            "--fit",
            str(cls.fit_path),
            "--benchmark",
            str(cls.benchmark),
            "--box",
            "0,7",
        )
        [cls.check] = sorted((cls.store / "checks").glob("*/check.json"))
        [cls.confirm] = sorted((cls.store / "benchmarks").glob("*/confirm-*.json"))
        [cls.sensitivity] = sorted((cls.store / "emulators").glob("*/sensitivity-*.json"))
        cls.runs_before = cls.runs_logged()
        cls.store_before = cls.store_digest()
        cls.out = cls.base / "report"
        cls.status, cls.stdout, cls.stderr = cls.report_main(cls.out, *cls.every_input())
        cls.markdown = (cls.out / "report.md").read_text()

    @classmethod
    def command(cls, *argv):
        status, out, err = cls.main(*argv)
        assert status == 0, (argv[0], out, err)

    @classmethod
    def main(cls, *argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cli, "REPO_ROOT", cls.root):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                status = cli.main(list(argv))
        return status, out.getvalue(), err.getvalue()

    @classmethod
    def every_input(cls) -> list:
        return [
            "--region",
            str(cls.region),
            "--sensitivity",
            str(cls.sensitivity),
            "--benchmark",
            str(cls.benchmark),
            "--check",
            str(cls.check),
            "--confirm",
            str(cls.confirm),
        ]

    @classmethod
    def report_main(cls, out, *arguments, fit=None):
        return cls.main(
            "report",
            "--spec",
            str(cls.spec_path),
            "--fit",
            str(fit or cls.fit_path),
            "--out",
            str(out),
            *arguments,
        )

    @classmethod
    def runs_logged(cls) -> int:
        path = cls.root / FAKE_MIMIC_RUNS
        return len(path.read_text().splitlines()) if path.exists() else 0

    @classmethod
    def store_digest(cls) -> dict:
        """Every file under the store with its SHA-256."""
        return {
            str(path.relative_to(cls.store)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(cls.store.rglob("*"))
            if path.is_file()
        }

    def json_of(self, path: Path) -> dict:
        return json.loads(Path(path).read_text())

    def free_text(self) -> list:
        return [text for p in self.spec.parameters.searched for text in (p.description, p.reason)]


class TestKnownGood(ReportCase):
    def test_the_report_is_written_from_stored_outputs_only(self):
        """Exit 0; report.md, report.json and the figures under --out; no Mimic run, no new or
        changed file in the store (no emulator fitted, nothing recomputed into it)."""
        self.assertEqual(self.status, 0, self.stderr)
        self.assertEqual(self.runs_logged(), self.runs_before)
        self.assertEqual(self.store_digest(), self.store_before)
        self.assertIn("wrote", self.stdout)
        self.assertTrue((self.out / "report.json").is_file())

    def test_the_recorded_validation_block_is_stated_in_the_region_and_benchmark_sections(self):
        """The fixture's region and benchmark were made under a fit with no criterion: each
        records ``not judged`` and the report states it once per section."""
        for path in (self.region / "region.json", self.benchmark):
            self.assertEqual(
                self.json_of(path)["validation"], {"status": "not judged", "records": []}
            )
        lines = [l for l in self.markdown.splitlines() if l.startswith("Emulator validation: ")]
        self.assertEqual(len(lines), 2)
        for line in lines:
            self.assertIn("not judged", line)

    def test_a_document_without_the_block_renders_its_sections_as_before(self):
        """The region and benchmark sections rendered from the loaded documents, and again with
        ``validation`` removed from each: they differ by that line (and the blank after it)."""
        inputs = report_module.load_inputs(
            self.spec_path, self.root, self.fit_path, region=self.region, benchmark=self.benchmark
        )
        inputs.sources.add("settings", Path("report.json"), b"", "settings")

        def rendered():
            w = report_module.Writer(inputs.sources)
            report_module._region_section(w, inputs)
            report_module._benchmark_section(w, inputs, [])
            return w.lines

        with_block = rendered()
        dict.__delitem__(inputs.region, "validation")
        dict.__delitem__(inputs.benchmark, "validation")
        without = rendered()
        at = [i for i, line in enumerate(with_block) if line.startswith("Emulator validation: ")]
        self.assertEqual(
            [line for i, line in enumerate(with_block) if i not in at and i - 1 not in at], without
        )

    def region_section(self, change=None, without=()):
        """The region section rendered from the loaded region, its ``change`` block set to
        ``change`` and ``without`` (top-level names, or ``volume.<name>``) removed."""
        inputs = report_module.load_inputs(
            self.spec_path, self.root, self.fit_path, region=self.region
        )
        inputs.sources.add("settings", Path("report.json"), b"", "settings")
        if change is not None:
            dict.__setitem__(inputs.region, "change", change)
        for name in without:
            holder = dict.__getitem__(inputs.region, "volume") if "." in name else inputs.region
            dict.__delitem__(holder, name.split(".")[-1])
        w = report_module.Writer(inputs.sources)
        report_module._region_section(w, inputs)
        return "\n".join(w.lines)

    def test_the_region_section_states_the_interval_scope_and_the_stored_stop_rule(self):
        """The scope is printed for any region, one stored before it was recorded included (no
        ``interval_scope``, no ``warnings`` renders without error); the stop-rule line only when
        the change block records ``stop_below``."""
        stored_format = self.region_section(without=("warnings", "volume.interval_scope"))
        self.assertIn("sampling only, this emulator", stored_format)
        self.assertNotIn("Stopping rule", stored_format)
        unruled = {"relative_change": 0.5, "stop_below": None, "stop_met": None}
        self.assertNotIn("Stopping rule", self.region_section(change=unruled))
        for met, text in ((True, "met"), (False, "not met")):
            ruled = {**unruled, "stop_below": 0.1, "stop_met": met}
            self.assertIn(
                f"Stopping rule (change below 0.1 [region]): {text}.",
                self.region_section(change=ruled),
            )

    def test_a_region_warning_is_printed_and_a_malformed_field_is_refused(self):
        """The stored warnings are printed as lines (an absent field prints none); a field that
        is not a list of strings is refused naming it."""
        inputs = report_module.load_inputs(
            self.spec_path, self.root, self.fit_path, region=self.region
        )
        inputs.sources.add("settings", Path("report.json"), b"", "settings")
        dict.__setitem__(inputs.region, "warnings", ["only two columns"])
        w = report_module.Writer(inputs.sources)
        report_module._region_section(w, inputs)
        self.assertIn("Warning: `only two columns`", w.lines)
        dict.__setitem__(inputs.region, "warnings", 7)
        with self.assertRaisesRegex(report_module.ReportError, "warnings"):
            report_module._region_section(report_module.Writer(inputs.sources), inputs)

    def test_the_benchmark_and_the_report_classify_the_stored_posterior_alike(self):
        """For the stored posterior, the benchmark's classes (:func:`benchmark.posterior_classes`)
        and the report's (:func:`report.posterior_classes` on the summary its loader keeps, as the
        parameter table reads them) are equal on every field for every searched parameter: both
        classify the one summary :func:`posterior.read_posterior` returns."""
        spec = load_calibration_spec(self.spec_path, self.root)
        fit = load_fit_definition(self.fit_path, spec)
        with StoreLock(self.store):
            _, posterior = benchmark_module.load_region_inputs(
                self.region, spec, fit, self.emulator
            )
        searched = spec.parameters.searched
        _, bench = base_module.posterior_classes(posterior, searched, 0.7, 0.5)
        inputs = report_module.load_inputs(
            self.spec_path, self.root, self.fit_path, region=self.region
        )
        report = report_module.posterior_classes(inputs.summary, 0.7, 0.5)
        self.assertEqual([c.name for c in bench], [parameter.name for parameter in searched])
        for cls in bench:
            self.assertEqual(report[cls.name], cls)

    def test_the_parameter_table_holds_the_fixture_values(self):
        """Each searched parameter's row: its description and reason from the fixture ranges
        file, its range [ranges], its 68% and 90% intervals as posterior.json records them, its
        non-implausible min-max as region.json records it, its 90% width fraction and its flags
        (constrained exactly when that width is at most 0.7)."""
        posterior = self.json_of(self.region / "posterior.json")
        region = self.json_of(self.region / "region.json")
        ranged = {entry["name"]: entry for entry in region["ranges"]}
        rows = {}
        for line in self.markdown.splitlines():
            match = re.match(r"^\| `(\w+)` \| (fixture description of \w+) \|", line)
            if match:
                rows[match.group(1)] = line
        self.assertEqual(list(rows), [p.name for p in self.spec.parameters.searched])
        *searched, inert = posterior["summary"]["parameters"]
        for entry in searched:
            name = entry["name"]
            row = rows[name]
            self.assertIn(f"| {FIXTURE_REASON.format(name=name)} |", row)
            low, high = next(p.range for p in self.spec.parameters.searched if p.name == name)
            self.assertIn(f"| {cell(low, 'ranges')} to {cell(high, 'ranges')} |", row)
            for level in (0.68, 0.9):
                interval = next(i for i in entry["intervals"] if i["level"] == level)
                a, b = interval["physical"]
                self.assertIn(f"| {cell(a, 'posterior')} to {cell(b, 'posterior')} |", row)
            a, b = ranged[name]["physical"]
            self.assertIn(f"| {cell(a, 'region')} to {cell(b, 'region')} |", row)
            width = next(i for i in entry["intervals"] if i["level"] == 0.9)[
                "width_fraction_of_searched_range"
            ]
            constrained = "yes" if width <= 0.7 else "no"
            self.assertIn(f"| {cell(width, 'posterior')} | {constrained} |", row)

    def test_the_inert_coordinate_row(self):
        """The last row is the inert coordinate, under the spec's inert-control name and marked
        as such: its range [spec] and scale, its 68% and 90% intervals as posterior.json records
        them, a region cell stating the region's conditioned value [region] (not "empty region"),
        its width and its flags. The table says the region's ranges are judged at the region's
        inert value."""
        posterior = self.json_of(self.region / "posterior.json")
        region = self.json_of(self.region / "region.json")
        control = self.spec.inert_control
        entry = posterior["summary"]["parameters"][-1]
        self.assertEqual((entry["name"], entry["inert"]), (control.name, True))
        self.assertEqual(posterior["inert"]["name"], control.name)
        [row] = [
            line
            for line in self.markdown.splitlines()
            if line.startswith(f"| `{control.name}` (inert coordinate) |")
        ]
        low, high = control.range
        self.assertIn(f"| {cell(low, 'spec')} to {cell(high, 'spec')} | `{control.scale}` |", row)
        for level in (0.68, 0.9):
            interval = next(i for i in entry["intervals"] if i["level"] == level)
            a, b = interval["physical"]
            self.assertIn(f"| {cell(a, 'posterior')} to {cell(b, 'posterior')} |", row)
        unit = region["settings"]["inert"]
        self.assertIn(f"| the region conditions it at unit value {cell(unit, 'region')} |", row)
        self.assertNotIn("empty region", row)
        width = next(i for i in entry["intervals"] if i["level"] == 0.9)[
            "width_fraction_of_searched_range"
        ]
        self.assertIn(f"| {cell(width, 'posterior')} | {'yes' if width <= 0.7 else 'no'} |", row)
        self.assertIn("max abs r with the searched parameters", row)
        self.assertIn("non-implausible min-max (at the region's inert value)", self.markdown)
        self.assertIn("judged with the inert coordinate at the region's value", self.markdown)

    def test_held_values_and_switches(self):
        """The template's held parameter and the spec's switch, with their values."""
        self.assertIn(
            "| `modules.parameters.GlobalBaryonFraction` | 0.17 [template] | held by the "
            "parameter ranges |",
            self.markdown,
        )
        self.assertIn("| `modules.parameters.AGNrecipe` | 2 [template] | a switch |", self.markdown)

    def test_the_shipped_point(self):
        """The shipped point's I per column and second-largest I as region.json records them, and
        its CDF per parameter worked out here from the stored draws: the fraction of draws whose
        unit coordinate is below the shipped one."""
        shipped = self.json_of(self.region / "region.json")["shipped"]
        self.assertIn(
            f"second-largest I {cell(shipped['second_largest'], 'region')}", self.markdown
        )
        for entry in shipped["I"]:
            self.assertIn(
                f"| `{entry['statistic']} {entry['label']}` | {cell(entry['I'], 'region')} |",
                self.markdown,
            )
        chain = np.load(self.region / "posterior-draws.npz")["chain"]
        draws = chain.reshape(-1, chain.shape[-1])
        for d, parameter in enumerate(self.spec.parameters.searched):
            q = np.mean(draws[:, d] < shipped["unit"][parameter.name])
            value = shipped["physical"][parameter.name]
            self.assertIn(
                f"| `{parameter.name}` | {cell(value, 'region')} | {cell(float(q), 'draws')} |",
                self.markdown,
            )

    def test_the_sensitivity_tables(self):
        """A section per statistic; the first row of smf_z0's table as the file holds it."""
        document = self.json_of(self.sensitivity)
        for statistic in document["statistics"]:
            self.assertIn(f"### `{statistic['name']}` (`{statistic['kind']}`)", self.markdown)
        column = document["statistics"][0]["columns"][0]
        entry = column["inputs"][0]
        self.assertIn(
            f"| `{column['label']}` | `{entry['input']}` | {cell(entry['first'], 'sensitivity')} | "
            f"{cell(entry['total'], 'sensitivity')} |",
            self.markdown,
        )

    def test_the_sensitivity_matrix_leads_the_section(self):
        """One row per statistic and a first row of modules, before the per-statistic tables."""
        document = self.json_of(self.sensitivity)
        lines = self.markdown.splitlines()
        header = next(i for i, line in enumerate(lines) if line.startswith("| statistic |"))
        first_table = lines.index(
            f"### `{document['statistics'][0]['name']}` (`{document['statistics'][0]['kind']}`)"
        )
        self.assertLess(header, first_table)
        self.assertTrue(lines[header + 2].startswith("| module |"))
        names = [line.split(" | ")[0][3:-1] for line in lines[header + 3 : first_table] if line]
        self.assertEqual(names, [statistic["name"] for statistic in document["statistics"]])

    def test_the_region(self):
        region = self.json_of(self.region / "region.json")
        volume, columns = region["volume"], region["masked_columns"]
        self.assertIn(
            f"Volume fraction {cell(volume['fraction'], 'region')} "
            f"({cell(volume['non_implausible'], 'region')} of {cell(volume['sample'], 'region')} "
            "points)",
            self.markdown,
        )
        self.assertIn(
            f"declared columns {cell(columns['declared'], 'region')}, emulated "
            f"{cell(columns['emulated'], 'region')}, usable {cell(columns['usable'], 'region')}",
            self.markdown,
        )

    def test_the_benchmark(self):
        """Its best run's seed and where it was made (a swarm point's generation; a polish
        point's start, batch and role), label, score, per-column breakdown, consistency and
        agreement values."""
        document = self.json_of(self.benchmark)
        best = document["best"]
        self.assertEqual(document["format_version"], 3)
        self.assertIn(best["phase"], ("swarm", "polish"))
        if best["phase"] == "swarm":
            made = f"`swarm` generation {cell(best['generation'], 'benchmark')}"
        else:
            made = (
                f"`polish` start {cell(best['start'], 'benchmark')} batch "
                f"{cell(best['batch'], 'benchmark')} (`{best['role']}`)"
            )
        self.assertIn(
            f"(swarm seed {cell(best['seed'], 'benchmark')}, {made}, SubSteps", self.markdown
        )
        self.assertIn(
            f"**{best['label']}**, score {cell(best['score'], 'benchmark')}", self.markdown
        )
        for column in best["score_breakdown"]["columns"]:
            self.assertIn(
                f"| `{column['statistic']} {column['label']}` | "
                f"{cell(column['weight'], 'benchmark')} | {cell(column['y'], 'benchmark')} | "
                f"{cell(column['target'], 'benchmark')} |",
                self.markdown,
            )
        consistency = best["consistency"]
        self.assertIn(
            f"second-largest I {cell(consistency['second_largest'], 'benchmark')}: "
            f"{consistency['label']}",
            self.markdown,
        )
        agreement = document["agreement"]
        self.assertIn(
            f"spread {cell(agreement['spread'], 'benchmark')} against "
            f"{cell(agreement['allowed'], 'benchmark')}",
            self.markdown,
        )

    def test_the_held_back_check_every_row_its_own_point(self):
        """Three points: snapshot 63's rows 0 and 1, each its own table row, and snapshot 58."""
        statistic = self.json_of(self.check)["check"]["statistics"][0]
        self.assertEqual(
            [(p["label"], p["rows"]) for p in statistic["points"]],
            [("snap063", [0]), ("snap063", [1]), ("snap058", [1])],
        )
        for point in statistic["points"]:
            self.assertIn(
                f"| `{point['label']}` | {cell(point['rows'][0], 'check')} | "
                f"{cell(point['y'], 'check')} | {cell(point['target'], 'check')} | "
                f"{cell(point['sigma_obs'], 'check')} | {cell(point['sigma_disc'], 'check')} | "
                f"{cell(point['variance'], 'check')} | "
                f"{cell(point['residual'], 'check')} | {cell(point['chi2'], 'check')} |",
                self.markdown,
            )
        self.assertIn(f"per point {cell(statistic['chi2_per_point'], 'check')}", self.markdown)

    def test_the_agreement_lines_and_the_benchmarks_own_thresholds(self):
        """The overall verdict is labelled; the benchmark's classification thresholds are cited
        [benchmark] beside it; it judged no parameter constrained (90% widths above 0.7), which
        the report says instead of an empty table."""
        document = self.json_of(self.benchmark)
        agreement = document["agreement"]
        self.assertEqual(document["constrained"], [])
        self.assertIn(
            f"x the lowest): the scores agree {'yes' if agreement['scores_agree'] else 'no'}.",
            self.markdown,
        )
        self.assertIn(
            "Overall agreement (the scores, and the best values of every parameter the benchmark "
            f"judged constrained): {'yes' if agreement['agree'] else 'no'}. The benchmark's own "
            "classification: constrained at a width of at most 0.7 [benchmark], degenerate above "
            "abs r 0.5 [benchmark]; the benchmark judged no parameter constrained, so no "
            "parameter's best values are compared.",
            self.markdown,
        )
        self.assertNotIn("| constrained parameter |", self.markdown)
        self.assertNotIn("differ from the report's", self.markdown)

    def test_units_labels_and_encoding(self):
        """The confirmation's volumes carry their unit; the sensitivity's draws are the
        emulator's; report.md is UTF-8."""
        box = self.json_of(self.confirm)["box"]
        self.assertIn(
            f"(volume {cell(box['volume_mpc3_h3'], 'confirm')} `(Mpc/h)^3`)", self.markdown
        )
        self.assertIn("[sensitivity] emulator draws (of the latent function)", self.markdown)
        self.assertNotIn("posterior draws", self.markdown)
        self.assertEqual((self.out / "report.md").read_bytes().decode("utf-8"), self.markdown)

    def confirm_section(self, document: dict) -> list:
        """The confirmation section rendered from ``document`` in place of the stored one."""
        inputs = report_module.load_inputs(self.spec_path, self.root, self.fit_path)
        inputs.sources.add("confirm", Path("confirm.json"), b"", "confirm")
        inputs.confirm = report_module.Record(document, self.confirm)
        w = report_module.Writer(inputs.sources)
        report_module._confirm_section(w, inputs)
        return w.lines

    def test_the_confirmation(self):
        """The statistics' floored count and largest difference in each unit, each column's three
        differences and flag, and both scores, as the file holds them."""
        document = self.json_of(self.confirm)
        for entry in document["statistics"]:
            largest = "".join(
                f"{cell(entry[value], 'confirm')} | "
                f"{'—' if entry[column] is None else '`' + entry[column] + '`'} | "
                for value, column in (
                    ("largest_abs_difference_sigma", "largest_column"),
                    ("largest_abs_difference", "largest_difference_column"),
                    ("largest_abs_difference_obs_sigma", "largest_obs_sigma_column"),
                )
            )
            self.assertIn(
                f"| `{entry['statistic']}` | {cell(entry['columns'], 'confirm')} | "
                f"{cell(entry['compared'], 'confirm')} | {cell(entry['floored'], 'confirm')} | "
                f"{largest}".rstrip(),
                self.markdown,
            )
        for column in document["columns"]:
            self.assertIn(
                f"| {cell(column['difference'], 'confirm')} | "
                f"{cell(column['difference_sigma'], 'confirm')} | "
                f"{cell(column['difference_obs_sigma'], 'confirm')} | ",
                self.markdown,
            )
        totals = document["scores"]
        self.assertIn(
            f"spec box {cell(totals['spec_box']['total'], 'confirm')}, "
            f"box {cell(totals['box']['total'], 'confirm')}.",
            self.markdown,
        )

    def test_a_confirmation_stored_before_the_scores_renders_as_it_did(self):
        """A file with no ``fit``, ``scores``, ``rule_version`` or ``difference`` fields prints the
        statistics table with its original columns, the column table of the sigma-unit difference
        and no score."""
        document = self.json_of(self.confirm)
        for key in ("fit", "scores", "rule_version"):
            del document[key]
        for entry in document["statistics"]:
            for key in ("floored", "largest_abs_difference", "largest_difference_column"):
                del entry[key]
            del entry["largest_abs_difference_obs_sigma"], entry["largest_obs_sigma_column"]
        for column in document["columns"]:
            del column["difference"], column["difference_obs_sigma"]
        lines = self.confirm_section(document)
        tables = [line for line in lines if line.startswith("|")]
        [first, *_] = document["statistics"]
        self.assertEqual(
            tables[0], "| statistic | columns | compared | largest abs difference | at |"
        )
        self.assertEqual(
            tables[2],
            f"| `{first['statistic']}` | {cell(first['columns'], 'confirm')} | "
            f"{cell(first['compared'], 'confirm')} | "
            f"{cell(first['largest_abs_difference_sigma'], 'confirm')} | "
            f"{'—' if first['largest_column'] is None else '`' + first['largest_column'] + '`'} |",
        )
        self.assertIn("| column | y (spec box) | y (box) | larger sigma | difference |", tables)
        self.assertTrue(any("Differences in units of the larger noise sigma." in x for x in lines))
        self.assertFalse(any("Score under" in line for line in lines))

    def test_the_scored_tables_name_each_unit(self):
        """A scored file's statistics table names the unit of every largest difference."""
        tables = [x for x in self.confirm_section(self.json_of(self.confirm)) if x[:1] == "|"]
        self.assertEqual(
            tables[0],
            "| statistic | columns | compared | floored | largest abs difference (sigma) | at | "
            "largest abs difference (output units) | at | "
            "largest abs difference (obs sigma) | at |",
        )

    def test_known_bad_a_confirmation_of_another_fit_is_refused(self):
        """A confirmation that records another fit definition than the report's is refused,
        naming the confirmation's ``fit.identity``."""
        document = self.json_of(self.confirm)
        document["fit"]["identity"] = "0" * 64
        with self.assertRaises(report_module.ReportError) as raised:
            self.confirm_section(document)
        self.assertIn("fit.identity", str(raised.exception))
        self.assertIn("0" * 64, str(raised.exception))

    def test_known_bad_a_floored_flag_that_is_not_a_boolean_is_refused(self):
        """Either run's ``floored`` flag that is not true or false is refused naming the field
        (not read by truthiness: the text "false" is true to Python)."""
        for run in ("spec_box", "box"):
            document = self.json_of(self.confirm)
            document["columns"][0][run]["floored"] = "false"
            with self.subTest(run=run), self.assertRaises(report_module.ReportError) as raised:
                self.confirm_section(document)
            self.assertIn(f"columns.0.{run}.floored", str(raised.exception))

    def test_every_figure_is_written_and_non_empty(self):
        """The corner figure, one per fitted statistic, one per held-back statistic: PNG files,
        each non-empty, and report.json lists the inputs and settings."""
        figures = sorted(path.name for path in (self.out / "figures").iterdir())
        self.assertEqual(figures, ["benchmark-smf_z0.png", "corner.png", "heldback-sfrd.png"])
        for name in figures:
            data = (self.out / "figures" / name).read_bytes()
            self.assertGreater(len(data), 1000, name)
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n", name)
            self.assertIn(f"`figures/{name}`", self.markdown)
        document = self.json_of(self.out / "report.json")
        self.assertEqual(document["settings"], {"width_threshold": 0.7, "r_threshold": 0.5})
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
                "check",
                "confirm",
            },
        )


class TestTracing(ReportCase):
    """The Campaign Manager's ruling on the citation form."""

    def test_every_number_is_followed_by_a_tag_the_sources_table_resolves(self):
        """Condition (2), its first part: no number without a tag, and every tag outside code
        spans (where labels such as ``[9.5, 9.6)`` live) resolved by the Sources table; condition
        (1): each tag listed once; condition (3): every listed tag cited by some number."""
        self.assertEqual(untraced(self.markdown, self.free_text()), [])
        sources, rows = sources_of(self.markdown)
        self.assertEqual(rows, len(sources), "a tag is listed twice")
        before, after = self.markdown.split("## Sources", 1)
        text = re.sub(r"`[^`]*`", " ", before + after.split("\n## ", 1)[1])
        self.assertLessEqual(set(TAG.findall(text)), set(sources))
        cited = {
            match.group(1)
            for match in re.finditer(NUMBER.pattern + r" \[([a-z][a-z0-9.-]*)\]", text)
        }
        self.assertEqual(set(sources), cited)

    def test_every_listed_file_is_at_its_path_with_its_sha256_and_names_one_file(self):
        sources, _ = sources_of(self.markdown)
        paths = []
        for tag, (relative, digest) in sources.items():
            path = (self.store / relative).resolve()
            self.assertTrue(path.is_file(), f"[{tag}] {relative}")
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest, tag)
            paths.append(path)
        self.assertEqual(len(set(paths)), len(paths), "two tags name one file")
        stored = {
            "region",
            "region.npz",
            "posterior",
            "draws",
            "benchmark",
            "sensitivity",
            "check",
            "confirm",
        }
        for tag in stored & set(sources):
            self.assertFalse(sources[tag][0].startswith(".."), f"[{tag}] is under the store")
        self.assertEqual(
            sources["settings"][0], os.path.relpath(self.out / "report.json", self.store.resolve())
        )

    def test_known_bad_the_checker_finds_an_untagged_number(self):
        """The control of the check itself: an untagged number, one followed by text, and one in
        a code span (ignored)."""
        self.assertEqual(untraced("score 3 [benchmark] and `0.5` here"), [])
        self.assertEqual(len(untraced("score 3 and 0.25 [check]")), 1)
        self.assertEqual(len(untraced("width 0.7.")), 1)


class TestLimitSentence(ReportCase):
    def copy_with(self, path: Path, edit) -> Path:
        """A copy of ``path``'s directory (same name, outside the store) with ``edit`` applied to
        its JSON document."""
        directory = tmp_path(self) / path.parent.name
        shutil.copytree(path.parent, directory)
        document = self.json_of(path)
        edit(document)
        (directory / path.name).write_text(json.dumps(document))
        return directory / path.name

    def test_the_limit_sentence_names_each_limit_its_sense_and_status(self):
        """Senses written into copies of the stored benchmark and check: smf_z0's first column
        ``upper`` at residual 0 (satisfied), its second ``lower`` at -1.5 (violated); the check's
        two snap063 points (rows 0 and 1, one label) ``upper`` at 2 (violated) and 0 (satisfied),
        each named with its row. The fixture's own two-sided report has no such sentence."""

        def benchmark(document):
            first, second = document["best"]["score_breakdown"]["columns"]
            first.update(sense="upper", residual=0.0)
            second.update(sense="lower", residual=-1.5)

        def check(document):
            first, second, _ = document["check"]["statistics"][0]["points"]
            first.update(sense="upper", residual=2.0)
            second.update(sense="upper", residual=0.0)

        columns = self.json_of(self.benchmark)["best"]["score_breakdown"]["columns"]
        names = [f"`{c['statistic']} {c['label']}`" for c in columns]
        out = tmp_path(self) / "report"
        status, _, err = self.report_main(
            out,
            "--benchmark",
            str(self.copy_with(self.benchmark, benchmark)),
            "--check",
            str(self.copy_with(self.check, check)),
        )
        self.assertEqual(status, 0, err)
        markdown = (out / "report.md").read_text()
        self.assertIn(
            f"Limits (one-sided targets): {names[0]} upper, satisfied (residual "
            f"{cell(0.0, 'benchmark')}); {names[1]} lower, violated (residual "
            f"{cell(-1.5, 'benchmark')}).",
            markdown,
        )
        self.assertIn(
            f"Limits (one-sided targets): `sfrd snap063 row 0` upper, violated (residual "
            f"{cell(2.0, 'check')}); `sfrd snap063 row 1` upper, satisfied (residual "
            f"{cell(0.0, 'check')}).",
            markdown,
        )
        self.assertNotIn("Limits (one-sided targets)", self.markdown)


class TestRefusals(ReportCase):
    def assert_refused(self, *arguments, fit=None, fragment=""):
        out = tmp_path(self) / "report"
        status, _, err = self.report_main(out, *arguments, fit=fit)
        self.assertEqual(status, 1, err)
        self.assertIn(fragment, err)
        self.assertFalse(out.exists(), "a refused report writes nothing")
        return err

    def test_known_bad_an_output_of_another_fit_definition_is_refused(self):
        """The region and the benchmark were written under the fit definition with sigma_disc
        100; a report under the one with 50 (another identity) refuses each, naming the file."""
        self.assert_refused(
            "--region",
            str(self.region),
            fit=self.other_fit_path,
            fragment=f"{self.region / 'region.json'}: fit_definition.identity",
        )
        err = self.assert_refused(
            "--benchmark",
            str(self.benchmark),
            fit=self.other_fit_path,
            fragment="records fit definition",
        )
        self.assertIn("benchmark.json", err)

    def test_known_bad_altered_or_mismatched_inputs(self):
        """A region.npz whose SHA-256 is not the recorded one; a confirmation without
        --benchmark; a check of another run than the benchmark's best; a spec edited after the
        outputs were written; an --out that exists; a width threshold out of range."""
        copy = tmp_path(self) / "region"
        shutil.copytree(self.region, copy)
        (copy / "region.npz").write_bytes(b"altered")
        self.assert_refused("--region", str(copy), fragment="SHA-256")
        self.assert_refused("--confirm", str(self.confirm), fragment="give --benchmark")
        check = json.loads(self.check.read_text())
        check["run"] = "0" * 64
        other = tmp_path(self) / "check.json"
        other.write_text(json.dumps(check))
        self.assert_refused(
            "--benchmark",
            str(self.benchmark),
            "--check",
            str(other),
            fragment="the benchmark's best run",
        )
        self.assert_refused("--width-threshold", "1.5", fragment="--width-threshold")
        status, _, err = self.report_main(self.out, "--region", str(self.region))
        self.assertEqual(status, 1)
        self.assertIn("exists", err)

    def test_known_bad_a_refused_benchmark_file_is_refused_by_every_reader(self):
        """One table of faults in a ``benchmark.json`` (unreadable, not JSON, not an object, a
        format version other than the int 3, another spec file, other searched parameters, no
        best key). Each row is refused naming the field at fault by ``check`` and ``confirm``
        (``BenchmarkError``) and ``report`` (``ReportError``), and exits 1 through ``cli.main``
        for the three commands."""

        def edited(change):
            def make(document):
                change(document)
                return json.dumps(document).encode()

            return make

        def stamp(version):
            return edited(lambda d: d.update(format_version=version))

        def bad_key(key):
            return edited(lambda d: d["best"].update(key=key))

        rows = (
            ("unreadable", None, "unreadable"),
            ("not JSON", lambda document: b"{", "not a benchmark.json"),
            ("not an object", lambda document: b"[1]", "not a JSON object"),
            *[(f"format {v!r}", stamp(v), "format_version") for v in (2, 4, "3", True)],
            ("no format", edited(lambda d: d.pop("format_version")), "format_version"),
            ("other spec", edited(lambda d: d["spec"].update(sha256="0" * 64)), "spec.sha256"),
            ("other searched", edited(lambda d: d.update(searched=["other"])), "searched"),
            ("no key", edited(lambda d: d["best"].pop("key")), "best.key"),
            ("short key", bad_key("a" * 63), "best.key"),
            ("upper-case key", bad_key("A" * 64), "best.key"),
        )
        check_path = tmp_path(self) / "check.yaml"
        check_path.write_text(yaml.safe_dump(CHECK, sort_keys=False))
        document = self.json_of(self.benchmark)
        inputs = SimpleNamespace(spec=self.spec)
        for name, make, fragment in rows:
            path = tmp_path(self) / f"{name}.json"
            if make is not None:
                path.write_bytes(make(json.loads(json.dumps(document))))
            readers = (
                (
                    "check",
                    lambda path=path: check_module.check_command(
                        self.spec_path, self.root, check_path, benchmark_file=path
                    ),
                    base_module.BenchmarkError,
                ),
                (
                    "confirm",
                    lambda path=path: confirm_module.read_benchmark_best(path, self.spec),
                    base_module.BenchmarkError,
                ),
                (
                    "report",
                    lambda path=path: report_module._load_benchmark(inputs, path),
                    report_module.ReportError,
                ),
            )
            for command, read, error in readers:
                with self.subTest(row=name, reader=command):
                    with self.assertRaises(error) as raised:
                        read()
                    self.assertIs(type(raised.exception), error)
                    self.assertIn(fragment, str(raised.exception))
            out = tmp_path(self) / f"out-{name}"
            commands = (
                ("check", "--check", str(check_path), "--benchmark", str(path)),
                ("confirm", "--fit", str(self.fit_path), "--benchmark", str(path), "--box", "0,7"),
                (
                    "report",
                    "--fit",
                    str(self.fit_path),
                    "--out",
                    str(out),
                    "--benchmark",
                    str(path),
                ),
            )
            for argv in commands:
                with self.subTest(row=name, exit=argv[0]):
                    status, _, err = self.main(argv[0], "--spec", str(self.spec_path), *argv[1:])
                    self.assertEqual(status, 1, err)
                    self.assertIn(fragment, err)

    def test_known_good_one_best_key_for_check_confirm_and_report(self):
        """The format-3 file the suite's own benchmark run wrote is read by ``check``, ``confirm``
        and ``report`` and gives the same best key in all three."""
        key = self.json_of(self.benchmark)["best"]["key"]
        self.assertEqual(self.json_of(self.check)["run"], key)
        self.assertEqual(confirm_module.read_benchmark_best(self.benchmark, self.spec).key, key)
        self.assertIn(key, self.markdown)

    def test_a_polish_best_is_placed_by_its_start_batch_and_role(self):
        """A format-3 file whose best is a polish point (the fixture's, its best replaced by its
        first polish evaluation, with that point's own fields): the report names its start,
        batch and role, as a polish point has no generation."""
        document = self.json_of(self.benchmark)
        swarm = document["swarms"][0]
        point = next(p for p in swarm["history"] if p["phase"] == "polish")
        document["best"] = {**document["best"], **point, "seed": swarm["seed"]}
        path = tmp_path(self) / "benchmark.json"
        path.write_text(json.dumps(document, indent=2) + "\n")
        out = tmp_path(self) / "report"
        status, _, err = self.report_main(
            out, "--region", str(self.region), "--benchmark", str(path)
        )
        self.assertEqual(status, 0, err)
        markdown = (out / "report.md").read_text()
        self.assertIn(
            f"(swarm seed {cell(swarm['seed'], 'benchmark')}, `polish` start "
            f"{cell(point['start'], 'benchmark')} batch {cell(point['batch'], 'benchmark')} "
            f"(`{point['role']}`), SubSteps",
            markdown,
        )
        self.assertNotIn("`polish` generation", markdown)

    def test_the_face_line_is_printed_only_when_the_benchmark_records_it(self):
        """``best.on_face`` names the parameters on a face of the search box on one line, says
        none is when none is, and a file without it prints no face line."""
        names = [parameter.name for parameter in self.spec.parameters.searched]
        cases = {
            "both faces": (dict.fromkeys(names) | {names[0]: "lower", names[1]: "upper"}, True),
            "no face": (dict.fromkeys(names), True),
            "not recorded": (None, False),
        }
        for label, (on_face, recorded) in cases.items():
            with self.subTest(label):
                document = self.json_of(self.benchmark)
                if on_face is None:
                    del document["best"]["on_face"]
                    del document["settings"]["search"]["domain"]
                else:
                    document["best"]["on_face"] = on_face
                path = tmp_path(self) / "benchmark.json"
                path.write_text(json.dumps(document, indent=2) + "\n")
                out = tmp_path(self) / "report"
                status, _, err = self.report_main(
                    out, "--region", str(self.region), "--benchmark", str(path)
                )
                self.assertEqual(status, 0, err)
                lines = [
                    line
                    for line in (out / "report.md").read_text().splitlines()
                    if "face of the search box" in line
                ]
                self.assertEqual(len(lines), 1 if recorded else 0)
                if label == "both faces":
                    self.assertIn(f"`{names[0]}` (lower), `{names[1]}` (upper)", lines[0])

    def test_the_null_control_and_verdict_are_printed_only_when_the_benchmark_records_them(self):
        """A benchmark of the previous layout (no ``verdict``, ``agreement.null`` or
        ``posterior.convergence``) prints no null-control paragraph; a current one prints the
        null's best scores, whether its scores agree, the verdict and the vacuous flag."""
        document = self.json_of(self.benchmark)
        null, verdict = document["agreement"]["null"], document["verdict"]
        scores = ", ".join(cell(score, "benchmark") for score in null["best_scores"])
        paragraphs = {}
        for label in ("current", "previous"):
            if label == "previous":
                del document["verdict"], document["agreement"]["null"]
                del document["agreement"]["vacuous"], document["posterior"]["convergence"]
            path = tmp_path(self) / f"{label}.json"
            path.write_text(json.dumps(document, indent=2) + "\n")
            out = tmp_path(self) / f"report-{label}"
            status, _, err = self.report_main(
                out, "--region", str(self.region), "--benchmark", str(path)
            )
            self.assertEqual(status, 0, err)
            lines = (out / "report.md").read_text().splitlines()
            paragraphs[label] = [line for line in lines if line.startswith("Null control")]
        self.assertEqual(paragraphs["previous"], [])
        [line] = paragraphs["current"]
        self.assertIn(f"best scores {scores}; spread", line)
        self.assertIn(f"the null's scores agree {'yes' if null['scores_agree'] else 'no'}", line)
        self.assertIn(f"the searches `{verdict['searches']}`", line)
        self.assertIn(f"vacuous {'yes' if verdict['vacuous'] else 'no'}", line)

    def test_known_bad_a_null_on_face_is_refused(self):
        """A stored ``best.on_face`` that is not an object of lower, upper or null is refused,
        exit 1, naming the field; nothing is written."""
        document = self.json_of(self.benchmark)
        document["best"]["on_face"] = None
        path = tmp_path(self) / "benchmark.json"
        path.write_text(json.dumps(document, indent=2) + "\n")
        out = tmp_path(self) / "report"
        status, _, err = self.report_main(
            out, "--region", str(self.region), "--benchmark", str(path)
        )
        self.assertEqual(status, 1, err)
        self.assertIn("best.on_face", err)
        self.assertFalse(out.exists())

    def test_known_bad_a_malformed_null_control_is_refused(self):
        """``agreement.null`` that is not an object, or whose ``best_scores`` is not a list, is
        refused, exit 1, naming the field; nothing is written."""
        cases = {
            "agreement.null": lambda null: False,
            "agreement.null.best_scores": lambda null: {**null, "best_scores": 6.84},
        }
        for field, malformed in cases.items():
            with self.subTest(field):
                document = self.json_of(self.benchmark)
                document["agreement"]["null"] = malformed(document["agreement"]["null"])
                path = tmp_path(self) / "benchmark.json"
                path.write_text(json.dumps(document, indent=2) + "\n")
                out = tmp_path(self) / "report"
                status, _, err = self.report_main(
                    out, "--region", str(self.region), "--benchmark", str(path)
                )
                self.assertEqual(status, 1, err)
                self.assertIn(field, err)
                self.assertFalse(out.exists())

    def region_copy(self, name: str, change=None, chain=None) -> Path:
        """A copy of the region directory whose ``posterior.json`` is changed by ``change`` (a
        function of its document) and, with ``chain``, whose draws are ``chain`` (``posterior.json``
        then records their SHA-256)."""
        copy = tmp_path(self) / name
        shutil.copytree(self.region, copy)
        document = json.loads((copy / "posterior.json").read_text())
        if chain is not None:
            buffer = io.BytesIO()
            np.savez(buffer, chain=chain)
            (copy / "posterior-draws.npz").write_bytes(buffer.getvalue())
            document["npz"]["sha256"] = hashlib.sha256(buffer.getvalue()).hexdigest()
        if change is not None:
            change(document)
        (copy / "posterior.json").write_text(json.dumps(document, indent=2) + "\n")
        return copy

    def test_known_bad_a_posterior_of_another_format_version_is_refused(self):
        """A format-1 posterior (the inert coordinate conditioned, listed in ``conditioned``, the
        chain of the searched parameters only, no ``inert`` record), and the written one stamped
        3: each refused, exit 1, by the version check before any other field (naming the file,
        the version found and the remedy), nothing written."""
        names = [parameter.name for parameter in self.spec.parameters.searched]
        stored = np.load(self.region / "posterior-draws.npz")["chain"]

        def format_1(document):
            document["format_version"] = 1
            del document["inert"], document["sampled"]
            document["conditioned"]["u_" + self.spec.inert_control.name] = 0.5
            document["summary"]["parameters"] = document["summary"]["parameters"][:-1]

        def format_3(document):
            document["format_version"] = 3

        for name, change, chain, found in (
            ("format-1", format_1, stored[:, :, : len(names)], 1),
            ("format-3", format_3, None, 3),
        ):
            with self.subTest(case=name):
                copy = self.region_copy(name, change, chain)
                err = self.assert_refused(
                    "--region",
                    str(copy),
                    fragment=(
                        f"{copy / 'posterior.json'}: a posterior of format version {found}, not 2"
                    ),
                )
                self.assertIn(
                    "refit the emulator and compute a new region with --posterior (a written "
                    "region is never replaced, and the old posterior's emulator is refused at "
                    "load)",
                    err,
                )

    def test_the_posterior_line_names_each_shortfall_by_its_reason(self):
        """The posterior's shortfalls rewritten to name every kind a shortfall can: the report's
        posterior line gives each by its own reason (an ESS figure only for an ESS shortfall, the
        chain length and split R-hat thresholds as the posterior records them), every number
        traced; a kind the posterior does not name, an empty list of kinds and kinds that are not
        a list are each refused, exit 1, naming the field."""
        names = [parameter.name for parameter in self.spec.parameters.searched]
        alpha, beta = names[0], names[1]

        def every_kind(document):
            document["convergence"]["shortfall"] = [
                {"name": alpha, "reason": "", "kinds": ["ess", "chain_length", "rhat"]},
                {"name": beta, "reason": "", "kinds": ["window", "rhat_unavailable"]},
            ]

        copy = self.region_copy("every-kind", every_kind)
        out = tmp_path(self) / "report"
        status, _, err = self.report_main(out, "--region", str(copy))
        self.assertEqual(status, 0, err)
        markdown = (out / "report.md").read_text()
        document = self.json_of(copy / "posterior.json")
        ess = {e["name"]: e["ess"] for e in document["convergence"]["parameters"]}
        settings = document["settings"]
        self.assertIn(
            f"; short of it: `{alpha}` ESS {cell(ess[alpha], 'posterior')}"
            f"; short of it: `{alpha}` chain shorter than "
            f"{cell(settings['min_chain_taus'], 'posterior')} tau"
            f"; short of it: `{alpha}` split R-hat above {cell(settings['rhat_max'], 'posterior')}"
            f"; short of it: `{beta}` tau not settled (no Sokal window, or a walker that never "
            f"moves); short of it: `{beta}` split R-hat unavailable; the prior's support",
            markdown,
        )
        self.assertNotIn(f"`{beta}` ESS", markdown)
        self.assertEqual(untraced(markdown, self.free_text()), [])

        for name, kinds, fragment in (
            ("unknown-kind", ["x"], "'x' is not a shortfall kind"),
            ("empty-kinds", [], "[] is not a non-empty list of shortfall kinds"),
            ("string-kinds", "ess", "'ess' is not a non-empty list of shortfall kinds"),
        ):

            def change(document, kinds=kinds):
                document["convergence"]["shortfall"] = [
                    {"name": alpha, "reason": "", "kinds": kinds}
                ]

            with self.subTest(case=name):
                err = self.assert_refused(
                    "--region", str(self.region_copy(name, change)), fragment=fragment
                )
                self.assertIn("convergence.shortfall.0.kinds", err)

    def test_known_bad_a_field_missing_and_a_locked_store(self):
        """A benchmark.json without its agreement block is not of the layout the report reads
        (exit 1, naming the file); a locked store refuses the report before anything is read."""
        document = json.loads(self.benchmark.read_text())
        del document["agreement"]
        other = tmp_path(self) / "benchmark.json"
        other.write_text(json.dumps(document))
        err = self.assert_refused("--benchmark", str(other), fragment="no such field")
        self.assertIn(f"{other}: agreement", err)
        document = json.loads(self.benchmark.read_text())
        document["best"]["score"] = "high"
        other.write_text(json.dumps(document))
        err = self.assert_refused("--benchmark", str(other), fragment="is not a number")
        self.assertIn(str(other), err)
        lock = self.store / LOCK_NAME
        lock.write_text("held by the test\n")
        try:
            self.assert_refused("--region", str(self.region), fragment=LOCK_NAME)
        finally:
            lock.unlink()

    def test_known_good_and_bad_a_store_named_by_the_override(self):
        """The store moved aside, so the spec's own ``store:`` does not exist: ``report`` with
        ``--store`` naming the moved store succeeds under the unchanged spec file, and without it
        refuses (``ReportError``, exit 1) naming the spec's store directory."""
        moved = tmp_path(self) / "moved-store"
        region = moved / self.region.relative_to(self.store)
        self.store.rename(moved)
        try:
            out = tmp_path(self) / "report"
            status, _, err = self.report_main(out, "--region", str(region))
            self.assertEqual(status, 1, err)
            self.assertIn(str(self.store), err)
            self.assertFalse(out.exists())
            status, _, err = self.main(
                "--store",
                str(moved),
                "report",
                "--spec",
                str(self.spec_path),
                "--fit",
                str(self.fit_path),
                "--out",
                str(out),
                "--region",
                str(region),
            )
            self.assertEqual(status, 0, err)
            self.assertTrue((out / "report.json").is_file())
        finally:
            moved.rename(self.store)

    def test_known_bad_an_out_inside_the_store(self):
        """--out inside the store (its root, a new directory under it, one under runs/) is
        refused and nothing is written there."""
        before = self.store_digest()
        for out in (self.store / "report", self.store / "runs" / "report", self.store):
            status, _, err = self.report_main(out, "--region", str(self.region))
            self.assertEqual(status, 1, err)
            self.assertTrue("inside the store" in err or "exists" in err, err)
        self.assertFalse((self.store / "report").exists())
        self.assertFalse((self.store / "runs" / "report").exists())
        self.assertEqual(self.store_digest(), before)

    def test_known_bad_a_sensitivity_elsewhere_or_of_another_emulator(self):
        """A copy of the sensitivity analysis outside the store; one under another emulator's
        directory of the store, recording that emulator (refused against the region's and the
        benchmark's emulator); a benchmark of another region or posterior than the one given."""
        copy = tmp_path(self) / self.sensitivity.name
        shutil.copyfile(self.sensitivity, copy)
        self.assert_refused("--sensitivity", str(copy), fragment="not under")
        other_id = "e" * 64
        directory = self.store / "emulators" / other_id
        directory.mkdir()
        try:
            document = json.loads(self.sensitivity.read_text())
            document["emulator"] = other_id
            other = directory / self.sensitivity.name
            other.write_text(json.dumps(document))
            self.assert_refused(
                "--region",
                str(self.region),
                "--sensitivity",
                str(other),
                fragment="the region's emulator",
            )
            self.assert_refused(
                "--benchmark",
                str(self.benchmark),
                "--sensitivity",
                str(other),
                fragment="the benchmark's emulator",
            )
        finally:
            shutil.rmtree(directory)
        for field in ("region", "posterior"):
            document = json.loads(self.benchmark.read_text())
            document[field]["sha256"] = "0" * 64
            other = tmp_path(self) / "benchmark.json"
            other.write_text(json.dumps(document))
            self.assert_refused(
                "--region",
                str(self.region),
                "--benchmark",
                str(other),
                fragment=f"records {field} SHA-256",
            )

    def test_a_fault_in_rendering_is_an_error_not_a_refusal(self):
        """A ValueError raised while a figure is drawn exits 2 (an internal error) and writes
        nothing; it is not mapped to a refused input."""
        out = tmp_path(self) / "report"
        with mock.patch.object(report_module, "render", side_effect=ValueError("drawing broke")):
            status, _, err = self.report_main(out, "--region", str(self.region))
        self.assertEqual(status, 2, err)
        self.assertIn("internal error", err)
        self.assertIn("drawing broke", err)
        self.assertFalse(out.exists())

    def test_a_benchmark_judged_with_other_thresholds(self):
        """A benchmark whose classification used a width threshold of 0.9 and judged one
        parameter constrained: its thresholds are cited [benchmark], the parameter named, its
        agreement row tabled, and the difference from the report's thresholds stated."""
        document = json.loads(self.benchmark.read_text())
        document["settings"]["width_threshold"] = 0.9
        document["constrained"] = ["SfrEfficiency"]
        document["agreement"]["parameters"] = [
            {
                "name": "SfrEfficiency",
                "best_scale_coordinates": [-1.5, -1.25, -1.0],
                "spread": 0.5,
                "interval_68_width": 0.75,
                "agree": True,
            }
        ]
        other = tmp_path(self) / "benchmark.json"
        other.write_text(json.dumps(document))
        out = tmp_path(self) / "report"
        status, _, err = self.report_main(out, "--benchmark", str(other))
        self.assertEqual(status, 0, err)
        markdown = (out / "report.md").read_text(encoding="utf-8")
        self.assertIn(
            "constrained at a width of at most 0.9 [benchmark], degenerate above abs r "
            "0.5 [benchmark]; the benchmark judged constrained `SfrEfficiency`.",
            markdown,
        )
        self.assertIn(
            "These thresholds differ from the report's, which the parameter table "
            "above uses (0.7 [settings] and 0.5 [settings])",
            markdown,
        )
        self.assertIn(
            "| `SfrEfficiency` | -1.5 [benchmark], -1.25 [benchmark], -1 [benchmark] | "
            "0.5 [benchmark] | 0.75 [benchmark] | yes |",
            markdown,
        )
        self.assertEqual(untraced(markdown, self.free_text()), [])

    def test_a_scale_only_override_keeps_the_ranges_tag(self):
        """A spec overriding SfrEfficiency's scale only (its range still the ranges file's) and
        Yield's range: the first range is tagged [ranges], the second [spec]."""
        raw = yaml.safe_load(self.spec_path.read_text())
        raw["parameters"]["overrides"] = [
            {"name": "SfrEfficiency", "scale": "linear"},
            {"name": "Yield", "range": [0.012, 0.05]},
        ]
        base = tmp_path(self)
        raw["store"] = str(base / "store")
        (base / "store").mkdir()
        spec_path = base / "spec.yaml"
        spec_path.write_text(yaml.safe_dump(raw, sort_keys=False))
        out = base / "report"
        status, _, err = self.main(
            "report", "--spec", str(spec_path), "--fit", str(self.fit_path), "--out", str(out)
        )
        self.assertEqual(status, 0, err)
        markdown = (out / "report.md").read_text(encoding="utf-8")
        self.assertIn("| 0.01 [ranges] to 0.25 [ranges] | `linear` |", markdown)
        self.assertIn("| 0.012 [spec] to 0.05 [spec] | `linear` |", markdown)
        self.assertEqual(untraced(markdown, self.free_text()), [])

    def test_known_bad_a_region_of_other_spec_bytes_than_the_report_cites(self):
        """The region is checked against the spec bytes the report registers and cites, not the
        file read again: with those bytes edited after the spec is loaded (the file on disk still
        the one the region records), the region is refused, exit 1, naming its spec.sha256."""
        read = report_module._read

        def edited(path, what):
            data = read(path, what)
            return data + b"\n# edited\n" if what == "spec" else data

        with mock.patch.object(report_module, "_read", edited):
            self.assert_refused("--region", str(self.region), fragment="region.json: spec.sha256")

    def test_known_bad_a_spec_changed_since_the_outputs(self):
        original = self.spec_path.read_bytes()
        try:
            self.spec_path.write_bytes(original + b"\n# edited\n")
            self.assert_refused("--region", str(self.region), fragment="region.json: spec.sha256")
        finally:
            self.spec_path.write_bytes(original)

    def test_a_report_without_outputs_and_another_width_threshold(self):
        """With no stored output the parameter table still reads the fixture ranges file (no
        posterior column); with --width-threshold 1 every parameter is constrained."""
        out = tmp_path(self) / "bare"
        status, _, err = self.report_main(out)
        self.assertEqual(status, 0, err)
        markdown = (out / "report.md").read_text()
        for parameter in self.spec.parameters.searched:
            self.assertIn(
                f"| `{parameter.name}` | {FIXTURE_DESCRIPTION.format(name=parameter.name)}"
                f" | {FIXTURE_REASON.format(name=parameter.name)} |",
                markdown,
            )
        self.assertNotIn("[posterior]", markdown)
        self.assertEqual(untraced(markdown, self.free_text()), [])
        wide = tmp_path(self) / "wide"
        status, _, err = self.report_main(
            wide, "--region", str(self.region), "--width-threshold", "1"
        )
        self.assertEqual(status, 0, err)
        rows = [
            line
            for line in (wide / "report.md").read_text().splitlines()
            if "fixture description of" in line
        ]
        self.assertEqual(len(rows), len(self.spec.parameters.searched))
        for row in rows:
            self.assertRegex(row, r"\[posterior\] \| yes \| (yes|no) \(")


class TestFigures(ReportCase):
    def test_a_multi_row_column_plots_each_row_as_a_held_back_point(self):
        """The held-back figure of sfrd: one target point per matched row (snapshot 63's rows 0
        and 1 apart, snapshot 58's row 1) and one model point per column; the legend holds one
        entry for the held-back points and one for the run."""
        statistic = self.json_of(self.check)["check"]["statistics"][0]
        figure = heldback_figure(self.spec, statistic)
        [ax] = figure.axes
        held = [c for c in ax.containers if "held back" in c.get_label()]
        self.assertEqual(len(held), 3)
        xs = [c.lines[0].get_xdata()[0] for c in held]
        self.assertEqual(len(set(xs)), 3, "every row is drawn at its own x")
        self.assertEqual(
            [t.get_text() for t in ax.get_legend().get_texts()],
            ["held back: every matched row", "run (noise sigma)"],
        )
        [model] = [c for c in ax.containers if c.get_label().startswith("run")]
        self.assertEqual(len(model.lines[0].get_xdata()), 2)


def corner_inputs(*grids):
    """Three parameters (pairs 0-1, 0-2, 1-2) and one 2 x 2 grid of fractions per pair."""
    names = [SimpleNamespace(name=name) for name in "ABC"]
    return SimpleNamespace(
        spec=SimpleNamespace(parameters=SimpleNamespace(searched=names)),
        region_npz={"pairs": np.array([[0, 1], [0, 2], [1, 2]]), "grid_fraction": np.array(grids)},
    )


class TestCornerScale(unittest.TestCase):
    def limits(self, *grids):
        figure = corner_figure(corner_inputs(*grids))
        return {ax.images[0].get_clim() for ax in figure.axes if ax.get_visible() and ax.images}

    def test_the_scale_runs_to_the_largest_finite_fraction_of_every_grid(self):
        nan = float("nan")
        grids = ([[0.0, 0.1], [0.05, nan]], [[0.25, 0.0], [0.0, 0.0]], [[nan, 0.2], [0.0, 0.0]])
        self.assertEqual(self.limits(*grids), {(0.0, 0.25)})

    def test_the_scale_is_unit_when_no_finite_fraction_is_positive_or_all_are_one(self):
        zeros, nans = [[0.0, 0.0], [0.0, 0.0]], [[math.nan] * 2] * 2
        ones = [[1.0, 1.0], [1.0, 1.0]]
        for grid in (zeros, nans, ones):
            self.assertEqual(self.limits(grid, grid, grid), {(0.0, 1.0)})


class TestHelpers(unittest.TestCase):
    def test_known_good_shipped_cdf_by_hand(self):
        """Draws 0.1, 0.2, 0.3, 0.4 of one parameter and 0.9 x 4 of another; shipped 0.25 and
        0.9: 2 of 4 below 0.25 (0.5), none strictly below 0.9 (0)."""
        draws = np.array([[0.1, 0.9], [0.2, 0.9], [0.3, 0.9], [0.4, 0.9]])
        self.assertEqual(shipped_cdf(draws, [0.25, 0.9]), [0.5, 0.0])

    def test_known_bad_shipped_cdf_at_the_edges(self):
        """Below every draw 0, above every draw 1."""
        draws = np.array([[0.2], [0.4]])
        self.assertEqual(shipped_cdf(draws, [0.0]), [0.0])
        self.assertEqual(shipped_cdf(draws, [1.0]), [1.0])

    def test_the_validation_line_tells_records_apart_and_is_absent_without_a_block(self):
        path = Path("document.json")

        def line_of(file, sha256, marginal, verdict="pass", **block):
            record = {"file": file, "sha256": sha256, "marginal": marginal, "verdict": verdict}
            status = {"status": "passed", "records": [record], **block}
            [line, blank] = report_module._validation_line(report_module.Record(status, path))
            self.assertEqual(blank, "")
            return line

        first = line_of("b.json", "a" * 64, False)
        marginal = line_of("b.json", "a" * 64, True)
        edited = line_of("b.json", "c" * 64, False)
        self.assertEqual(len({first, marginal, edited}), 3)
        self.assertIn("marginal", marginal)
        self.assertNotIn("marginal", first)
        self.assertIn("b.json", first)
        self.assertIn("a" * 12, first)
        self.assertIn("c" * 12, edited)
        overridden = line_of("b.json", "a" * 64, False, "fail", status="overridden", reason="why")
        for text in ("overridden", "why", "fail"):
            self.assertIn(text, overridden)
        with self.assertRaises(report_module.ReportError) as caught:
            line_of("b.json", None, False)
        self.assertIn("sha256", str(caught.exception))
        self.assertIn(str(path), str(caught.exception))
        campaign = report_module.Record({"volume": {}}, path)
        self.assertEqual(report_module._validation_line(campaign.get("validation")), [])

    def test_number_format(self):
        self.assertEqual(_format(3), "3")
        self.assertEqual(_format(0.123456789), "0.123457")
        self.assertEqual(_format(None), NOT_FINITE)
        self.assertEqual(_format(math.inf), NOT_FINITE)
        with self.assertRaises(TypeError):
            _format("3")
        with self.assertRaises(TypeError):
            _format(True)


def posterior_record(r_ab: float, r_az: float = 0.9) -> report_module.Record:
    """``posterior.json`` with the fields the parameter table reads: three linear parameters A, B,
    C on [0, 1], then the inert coordinate Z (marked), each with 68% and 90% intervals, and the
    correlation r(A, B) = ``r_ab``, r(A, C) = 0.1, r(B, C) = 0, r(A, Z) = ``r_az`` (a strong
    inert correlation planted), r(B, Z) = r(C, Z) = 0."""
    intervals = [
        {"level": level, "unit": pair, "scale_coordinate": pair, "physical": pair}
        for level, pair in ((0.68, [0.4, 0.6]), (0.9, [0.3, 0.7]))
    ]
    parameters = [
        {
            "name": name,
            "inert": name == "Z",
            "scale": "linear",
            "searched_range": [0.0, 1.0],
            "intervals": intervals,
        }
        for name in "ABCZ"
    ]
    r = [
        [1.0, r_ab, 0.1, r_az],
        [r_ab, 1.0, 0.0, 0.0],
        [0.1, 0.0, 1.0, 0.0],
        [r_az, 0.0, 0.0, 1.0],
    ]
    summary = {
        "levels": [0.68, 0.9],
        "parameters": parameters,
        "correlation": {"r": r},
        "r_threshold": 0.5,
        "draws": 400,
    }
    return report_module.Record({"summary": summary}, Path("posterior.json"))


def sensitivity_record(entries) -> report_module.Record:
    """A sensitivity analysis of one column ``c0`` of statistic ``s`` with one input per entry
    ``(input, acts_only_together, moves)``, the fields the report's table reads."""
    inputs = [
        {
            "input": name,
            "first": 0.0,
            "total": 0.5,
            "total_draws": {"sd": 0.0},
            "acts_only_together": together,
            "moves": moves,
            "range": 0.1,
            "direction": "flat",
        }
        for name, together, moves in entries
    ]
    document = {
        "emulator": "e" * 64,
        "settings": {"substeps": 10, "n": 64, "draws": 2},
        "inert_inputs": [],
        "statistics": [
            {
                "name": "s",
                "kind": "mass_function",
                "range_units": "dex",
                "columns": [{"label": "c0", "inputs": inputs}],
            }
        ],
    }
    return report_module.Record(document, Path("sensitivity.json"))


def fit_observing(sigmas: dict) -> SimpleNamespace:
    """A fit stand-in whose ``observed(statistic)`` gives each masked column's sigma, by statistic
    then label, and raises KeyError for a statistic outside ``sigmas``."""

    def observed(statistic):
        return tuple(
            SimpleNamespace(column=SimpleNamespace(label=label), sigma=sigma)
            for label, sigma in sigmas[statistic].items()
        )

    return SimpleNamespace(observed=observed)


def matrix_document() -> report_module.Record:
    """A sensitivity analysis of four statistics over the inputs ``u_A`` and ``u_B``. ``masked``
    has two columns: c0 (total 0.3 for A) and c1 (total 0.6 for A, 0.75 range). ``zero`` and
    ``outside`` have one column each; ``empty`` has none."""

    def entry(name, total, range_, direction):
        return {"input": name, "total": total, "range": range_, "direction": direction}

    def statistic(name, columns):
        return {"name": name, "kind": "k", "range_units": "dex", "columns": columns}

    document = {
        "statistics": [
            statistic(
                "masked",
                [
                    {"label": "c0", "inputs": [entry("u_A", 0.3, 0.1, "increases")]},
                    {
                        "label": "c1",
                        "inputs": [
                            entry("u_A", 0.6, 0.75, "decreases"),
                            entry("u_B", 0.2, 0.125, "flat"),
                        ],
                    },
                ],
            ),
            statistic("zero", [{"label": "z0", "inputs": [entry("u_A", 0.4, 0.5, "increases")]}]),
            statistic("outside", [{"label": "o0", "inputs": [entry("u_A", 0.5, 2.0, "flat")]}]),
            statistic("empty", []),
        ]
    }
    return report_module.Record(document, Path("sensitivity.json"))


class TestSensitivityMatrix(unittest.TestCase):
    """The matrix's cells, order and dashes, from a hand-built analysis."""

    SIGMAS = {"masked": {"c0": 0.1, "c1": 0.5}, "zero": {"z0": 0.0}}
    MODULES = {"A": ("zeta",), "B": ("eta", "zeta"), "C": ("eta",)}

    def rows(self, parameters=("A", "B", "C", "D")) -> list:
        sources = report_module.Sources(Path("store"))
        sources.add("sensitivity", Path("sensitivity.json"), b"", "sensitivity")
        w = report_module.Writer(sources)
        report_module._sensitivity_matrix(
            w, matrix_document(), fit_observing(self.SIGMAS), parameters, self.MODULES
        )
        return [line[2:-2].split(" | ") for line in w.lines if line.startswith("| ")]

    def test_known_good_order_modules_and_cells(self):
        """Parameters run by first module (eta: B then C by spec order; zeta: A), then the
        undeclared D; B sits under both its modules. The masked cell for A is column c1 (total
        0.6 beats 0.3), its range 0.75 over sigma_obs 0.5 is 1.5."""
        header, module, masked, *rest = self.rows()
        self.assertEqual(header, ["statistic", "`B`", "`C`", "`A`", "`D`"])
        self.assertEqual(module, ["module", "`eta`, `zeta`", "`eta`", "`zeta`", "ungrouped"])
        self.assertEqual(masked[0], "`masked`")
        self.assertEqual(
            masked[3],
            "0.6 [sensitivity] decreases, 0.75 [sensitivity] dex at `c1` "
            "(1.5 [sensitivity] sigma_obs)",
        )
        self.assertEqual(
            masked[1],
            "0.2 [sensitivity] flat, 0.125 [sensitivity] dex at `c1` "
            "(0.25 [sensitivity] sigma_obs)",
        )

    def test_the_ratio_is_absent_without_a_usable_sigma_obs(self):
        """A statistic outside the fit and a column whose sigma_obs is 0 show no ratio."""
        _, _, _, zero, outside, _ = self.rows()
        self.assertEqual(zero[3], "0.4 [sensitivity] increases, 0.5 [sensitivity] dex at `z0`")
        self.assertEqual(outside[3], "0.5 [sensitivity] flat, 2 [sensitivity] dex at `o0`")

    def test_dashes_where_no_column_has_the_input(self):
        """No supported column, or no column with the parameter's input, shows dashes."""
        *_, empty = self.rows()
        self.assertEqual(empty, ["`empty`", "-", "-", "-", "-"])
        masked = self.rows()[2]
        self.assertEqual((masked[2], masked[4]), ("-", "-"))

    def test_the_section_leads_with_the_matrix_grouped_by_the_package_modules(self):
        """The section reads the spec's package: A is declared by module m, Z by none (last, under
        ungrouped); the matrix comes before the per-statistic table."""
        root = tmp_path(self)
        info = root / "models" / "pkg" / "modules" / "m" / "module_info.yaml"
        info.parent.mkdir(parents=True)
        info.write_text("module:\n  name: m\n  dependencies:\n    parameters: [A]\n")
        spec = SimpleNamespace(
            parameters=SimpleNamespace(
                searched=(SimpleNamespace(name="Z"), SimpleNamespace(name="A"))
            ),
            repo_root=root,
            model="pkg",
        )
        sources = report_module.Sources(Path("store"))
        sources.add("sensitivity", Path("sensitivity.json"), b"", "sensitivity")
        w = report_module.Writer(sources)
        inputs = SimpleNamespace(
            sensitivity=sensitivity_record([("u_A", False, True), ("u_Z", False, True)]),
            spec=spec,
            fit=fit_observing({}),
        )
        report_module._sensitivity_section(w, inputs)
        rows = [line[2:-2].split(" | ") for line in w.lines if line.startswith("| ")]
        self.assertEqual(rows[0], ["statistic", "`A`", "`Z`"])
        self.assertEqual(rows[1], ["module", "`m`", "ungrouped"])
        matrix = next(i for i, line in enumerate(w.lines) if line.startswith("| statistic |"))
        self.assertLess(matrix, w.lines.index("### `s` (`mass_function`)"))


class TestDerivedFields(unittest.TestCase):
    """The fields the report derives rather than copies, each through the report's own code. Read
    from report.py: the parameter table's *degenerate* cell (``_parameters_section``: the summary
    rebuilt from ``posterior.json`` by ``posterior.summary_of``, then ``posterior.classify`` at the
    report's thresholds, then the flag, ``max abs r`` and partners written into one cell) and the
    sensitivity table's *role* (``_sensitivity_section``: "acts only together" when the entry's
    ``acts_only_together`` flag is set, else "moves it" when ``moves`` is, else empty). Every
    other field of those tables is a value copied from its file."""

    def writer(self) -> report_module.Writer:
        sources = report_module.Sources(Path("store"))
        for tag in ("posterior", "settings", "ranges", "region", "sensitivity", "spec"):
            sources.add(tag, Path(f"{tag}.json"), b"", tag)
        return report_module.Writer(sources)

    def degenerate_cells(self, r_ab: float) -> dict:
        """Each parameter's last cell of the parameter table, by name."""
        searched = tuple(
            SimpleNamespace(name=n, description="d", reason="r", range=[0.0, 1.0], scale="linear")
            for n in "ABC"
        )
        spec = SimpleNamespace(
            parameters=SimpleNamespace(overrides=(), searched=searched),
            held_fixed=(),
            inert_control=SimpleNamespace(name="Z", range=(0.0, 1.0), scale="linear"),
        )
        record = posterior_record(r_ab)
        inputs = SimpleNamespace(
            spec=spec,
            posterior=record,
            summary=posterior_module.summary_of(record, record.path),
            region=report_module.Record(
                {"ranges": [], "settings": {"inert": 0.5}}, Path("region.json")
            ),
            width_threshold=0.7,
            r_threshold=0.5,
        )
        w = self.writer()
        report_module._parameters_section(w, inputs)
        cells = {}
        for name in "ABC":
            [row] = [line for line in w.lines if line.startswith(f"| `{name}` |")]
            cells[name] = row[2:-2].split(" | ")[-1]
        [row] = [line for line in w.lines if line.startswith("| `Z` (inert coordinate) |")]
        cells["Z"] = row[2:-2].split(" | ")[-1]
        return cells

    def roles(self, entries) -> dict:
        """Each input's role cell of the sensitivity table, by input."""
        w = self.writer()
        report_module._sensitivity_section(
            w,
            SimpleNamespace(
                sensitivity=sensitivity_record(entries),
                spec=SimpleNamespace(
                    parameters=SimpleNamespace(searched=()), repo_root=Path("none"), model="none"
                ),
                fit=fit_observing({}),
            ),
        )
        rows = [line[2:-2].split(" | ") for line in w.lines if line.startswith("| `c0` |")]
        return {cells[1].strip("`"): cells[5] for cells in rows}

    def test_known_good_degenerate_partner_and_max_abs_r(self):
        """r(A, B) 0.8 > 0.5: A is degenerate with partner B, its max |r| max(0.8, 0.1) = 0.8 (its
        0.9 with the inert coordinate Z not counted); B likewise with A (max(0.8, 0)); C's max |r|
        is max(0.1, 0) = 0.1, not degenerate. Z, judged against A, B and C, is degenerate with A
        (0.9)."""
        cells = self.degenerate_cells(0.8)
        self.assertEqual(cells["A"], "yes (max abs r 0.8 [posterior]; with `B`)")
        self.assertEqual(cells["B"], "yes (max abs r 0.8 [posterior]; with `A`)")
        self.assertEqual(cells["C"], "no (max abs r 0.1 [posterior])")
        self.assertEqual(
            cells["Z"], "yes (max abs r with the searched parameters 0.9 [posterior]; with `A`)"
        )

    def test_known_bad_an_r_of_0_4_is_not_degenerate(self):
        """r(A, B) 0.4 is not above 0.5: A is not degenerate and has no partner, max |r| 0.4,
        although its r with the inert coordinate Z is 0.9 (the inert coordinate never makes a
        searched parameter degenerate)."""
        cells = self.degenerate_cells(0.4)
        self.assertEqual(cells["A"], "no (max abs r 0.4 [posterior])")
        self.assertEqual(cells["B"], "no (max abs r 0.4 [posterior])")

    def test_known_good_the_report_and_the_benchmark_classify_alike(self):
        """One posterior with a strong inert correlation planted (Z = A + small noise, r about
        0.99), its summary rebuilt from its document: the report's classes
        (:func:`report.posterior_classes`, inert row included) and the benchmark's
        (:func:`benchmark.posterior_classes`, the searched rows only) are equal for A, B and C on
        every field, and neither pairs a searched parameter with Z."""
        rng = np.random.default_rng(31)
        a, b = rng.random((400, 8)), rng.random((400, 8))
        c = np.clip(0.5 * a + 0.5 * rng.random((400, 8)), 0, 1)
        z = np.clip(a + rng.normal(0.0, 0.02, (400, 8)), 0, 1)
        chain = np.stack([a, b, c, z], axis=2)
        parameters = tuple(
            SimpleNamespace(name=n, scale="linear", range=(0.0, 1.0)) for n in "ABC"
        ) + (
            SimpleNamespace(name="Z", scale="log", range=(0.1, 10.0)),
        )
        summary = posterior_module.summarise(
            posterior_module.Draws(chain, parameters, None, inert=True), (0.68, 0.9, 0.9974)
        )
        self.assertGreater(summary.correlation[0, 3], 0.95)
        document = json.loads(json.dumps({"summary": summary.as_json()}))
        rebuilt = posterior_module.summary_of(document, "posterior.json")
        report_classes = report_module.posterior_classes(rebuilt, 0.7, 0.5)
        stored = SimpleNamespace(summary=rebuilt, path="posterior.json")
        _, bench_classes = base_module.posterior_classes(stored, parameters[:3], 0.7, 0.5)
        self.assertEqual([c.name for c in bench_classes], ["A", "B", "C"])
        for cls in bench_classes:
            self.assertEqual(report_classes[cls.name], cls)
            self.assertNotIn("Z", cls.partners)
        self.assertTrue(report_classes["A"].degenerate)  # with C, r about 0.7
        self.assertEqual(report_classes["A"].partners, ("C",))
        z_class = report_classes["Z"]
        self.assertEqual((z_class.inert, z_class.degenerate), (True, True))
        self.assertIn("A", z_class.partners)

    def test_known_good_an_input_acting_only_together_shows_that_role(self):
        """An input acting only together also moves the column (its total is at least its total
        minus first-order, 0.05): the role shown is "acts only together", not "moves it"."""
        roles = self.roles([("x1", True, True)])
        self.assertEqual(roles, {"x1": "acts only together"})

    def test_known_bad_a_mover_alone_is_not_shown_acting_only_together(self):
        """The same entry without the flag shows "moves it", and one with neither flag no role."""
        roles = self.roles([("x2", False, True), ("x3", False, False)])
        self.assertEqual(roles, {"x2": "moves it", "x3": ""})


if __name__ == "__main__":
    unittest.main()
