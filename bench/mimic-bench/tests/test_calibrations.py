"""The calibrations files (``bench/calibrations/*.yaml``): each agrees with the repository files it
records. The test reads repository files only, never the run store."""

import copy
import hashlib
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import REPO_ROOT  # noqa: E402
from mimic_bench import benchmark_base, search  # noqa: E402
from mimic_bench.calibration_spec import load_calibration_spec  # noqa: E402
from mimic_bench.fit_definition import load_fit_definition  # noqa: E402
from mimic_bench.metadata import RANGES_FILENAME  # noqa: E402

CALIBRATIONS_DIR = REPO_ROOT / "bench" / "calibrations"
CALIBRATIONS = sorted(CALIBRATIONS_DIR.glob("*.yaml"))
FILE_SECTIONS = ("fit_definition", "spec", "template", "parameter_ranges")

RELEASED_SPECS = {
    ("v1.8", "bench/mimic-bench/specs/sage16-calibration.yaml"): {
        "sha256": "ff4f0e74528d0b21f38861f89f577f7d0e5aacea1f83e0dff8a190f8ee1ce188",
        "sha256_without_store": "abd606b1c94e70017bf6a6a7b01855b9a7de03ae526a261a1bc6baaf603ecd09",
    },
}
"""The released specs a ``receipts_spec`` may name, by release and path. They are pinned here
because a clone may lack the tags; ``TestReleasedSpecs`` checks each against its tag where it
exists."""


def without_store(data):
    """A spec file's bytes with its ``store:`` entry removed: its line and the comment lines
    directly above it."""
    kept = []
    for line in data.splitlines(keepends=True):
        if not line.startswith(b"store:"):
            kept.append(line)
            continue
        while kept and kept[-1].startswith(b"#"):
            kept.pop()
    return b"".join(kept)


def sha256_without_store(data):
    return hashlib.sha256(without_store(data)).hexdigest()


def set_name(document):
    """The name of a calibrations document's file, without the extension and any ``-rN``."""
    names = [document[key] for key in ("model", "variant", "simulation") if key in document]
    return "-".join(names + [f"ss{document['substeps']}"])


def run_settings(run):
    """A loaded run file's top-level settings and model parameters, by name."""
    top_level = {key: value for key, value in run.items() if not isinstance(value, dict)}
    return {**top_level, **run["modules"]["parameters"]}


def variant_options(template, shipped, searched):
    """The settings of a loaded template that the package's shipped run file for the simulation
    lacks or sets to another value, less those a calibrations document gives itself (``SubSteps``
    and the ``searched`` parameters)."""
    shipped = run_settings(shipped)
    given = {"SubSteps", *(p.name for p in searched)}
    return {
        key: value
        for key, value in run_settings(template).items()
        if key not in given and (key not in shipped or shipped[key] != value)
    }


def in_order(value):
    """A loaded YAML value with each mapping as its items in file order: Mimic runs phases in the
    order a run file lists them, which the equality of mappings does not see."""
    if isinstance(value, dict):
        return [(key, in_order(item)) for key, item in value.items()]
    if isinstance(value, list):
        return [in_order(item) for item in value]
    return value


def search_defaults(dimension):
    """The defaults of the ``benchmark`` options that shape its search, for ``dimension`` searched
    parameters."""
    return {
        "seeds": list(benchmark_base.DEFAULT_SEEDS),
        "size": benchmark_base.default_size(dimension),
        "generations": benchmark_base.DEFAULT_GENERATIONS,
        "starts": search.DEFAULT_STARTS,
        "start_separation": search.DEFAULT_SEPARATION,
        "polish_max_iterations": benchmark_base.DEFAULT_POLISH_MAX_ITERATIONS,
        "polish_max_runs": benchmark_base.DEFAULT_POLISH_MAX_RUNS,
        "width_threshold": benchmark_base.DEFAULT_WIDTH_THRESHOLD,
    }


def calibration_failures(document, repo_root, released=RELEASED_SPECS):
    """What is wrong with a calibrations document (as the YAML loader returns it) against the files
    under ``repo_root`` and the ``released`` specs: each entry starts with the section or key at
    fault."""
    failures = []
    for section in FILE_SECTIONS:
        path = repo_root / document[section]["path"]
        if not path.is_file():
            failures.append(f"{section}.path: {path} does not exist")
        elif hashlib.sha256(path.read_bytes()).hexdigest() != document[section]["sha256"]:
            failures.append(f"{section}.sha256: differs from {path}")
    if failures:
        return failures
    if "receipts_spec" in document:
        receipts, spec_path = document["receipts_spec"], document["spec"]["path"]
        pinned = released.get((receipts.get("release"), spec_path))
        if pinned is None or receipts != {"release": receipts["release"], **pinned}:
            return [f"receipts_spec: is not the spec of a release pinned for {spec_path}"]
        data = (repo_root / spec_path).read_bytes()
        loaded = {key: value for key, value in yaml.safe_load(data).items() if key != "store"}
        if sha256_without_store(data) != pinned["sha256_without_store"] or loaded != yaml.safe_load(
            without_store(data)
        ):  # the second: a multi-line store value may not swallow other entries
            failures.append(
                f"receipts_spec.sha256_without_store: {spec_path} differs from the released spec "
                "in more than its store: entry"
            )
            return failures
    spec = load_calibration_spec(repo_root / document["spec"]["path"], repo_root)
    expected = {
        "template": str(spec.template.relative_to(repo_root)),
        "parameter_ranges": f"models/{spec.model}/{RANGES_FILENAME}",
    }
    for section, path in expected.items():
        if document[section]["path"] != path:
            failures.append(f"{section}.path: is {document[section]['path']}, the spec's is {path}")
    box = {"first": spec.box.first_file, "last": spec.box.last_file}
    for key, found, wanted in (
        ("model", document["model"], spec.model),
        ("simulation", document["simulation"], spec.simulation),
        ("tree_files", document["tree_files"], box),
    ):
        if found != wanted:
            failures.append(f"{key}: is {found}, the spec's is {wanted}")
    template = load(spec.template)
    shipped = load(
        repo_root / "models" / spec.model / "input" / f"{spec.model}_{spec.simulation}.yaml"
    )
    modules, shipped_modules = template["modules"], shipped["modules"]
    for key in sorted((modules.keys() | shipped_modules.keys()) - {"parameters"}):
        if in_order(modules.get(key)) != in_order(shipped_modules.get(key)):
            failures.append(
                f"modules.{key}: the template's differs from the shipped run file's, which "
                "options cannot record"
            )
    options = variant_options(template, shipped, spec.parameters.searched)
    if document.get("options", {}) != options or ("options" in document and not options):
        failures.append(
            f"options: are {document.get('options')}, the template differs from the shipped run "
            f"file by {options}"
        )
    if ("variant" in document) != bool(options):
        failures.append(
            f"variant: is {document.get('variant')}, and a file has one if and only if its "
            "template differs from the shipped run file"
        )
    substeps = spec.substeps
    low, high = substeps.range or (substeps.fixed, substeps.fixed)
    if not low <= document["substeps"] <= high:
        failures.append(f"substeps: {document['substeps']} is outside the spec's ({low}, {high})")
    fit = load_fit_definition(repo_root / document["fit_definition"]["path"], spec)
    if fit.identity != document["fit_definition"]["identity"]:
        failures.append(f"fit_definition.identity: is {document['fit_definition']['identity']}")
    if fit.name != document["fit_definition"].get("name"):
        failures.append(
            f"fit_definition.name: is {document['fit_definition'].get('name')}, "
            f"the fit's is {fit.name}"
        )
    searched = spec.parameters.searched
    if list(document["parameters"]) != [p.name for p in searched]:
        failures.append("parameters: names differ from the spec's searched parameters")
    else:
        for p in searched:
            value = document["parameters"][p.name]
            if not p.range[0] <= value <= p.range[1]:
                failures.append(f"parameters.{p.name}: {value} is outside {p.range}")
    defaults = search_defaults(len(searched))
    for key, value in document.get("search_settings", {}).items():
        if key not in defaults or value == defaults[key]:
            failures.append(f"search_settings.{key}: {value} is not a departure from {defaults}")
    return failures


def re_recording_failures(current, earlier):
    """What a re-recorded calibrations document changes that it may not, against the withdrawn
    document it re-records.

    The digests of the template, the parameter ranges and the fit definition's file may differ. The
    spec's may differ only under a ``receipts_spec`` that names the spec the earlier document's
    receipts were made under; :func:`calibration_failures` checks that the two specs differ in
    their ``store:`` entry alone.
    """
    current, earlier = copy.deepcopy(current), copy.deepcopy(earlier)
    failures = []
    receipts = current.pop("receipts_spec", None)
    earlier_receipts = earlier.pop("receipts_spec", None)
    if receipts is None:
        if earlier_receipts is not None:
            failures.append("receipts_spec: dropped")
    else:
        wanted = (earlier_receipts or earlier["spec"])["sha256"]
        if receipts["sha256"] != wanted:
            failures.append(f"receipts_spec.sha256: is not the receipts' spec, {wanted}")
        if earlier_receipts is not None and receipts != earlier_receipts:
            failures.append("receipts_spec: differs from the earlier document's")
        del current["spec"]["sha256"], earlier["spec"]["sha256"]
    for document in (current, earlier):
        document.pop("re_records", None)
        for section in ("template", "parameter_ranges", "fit_definition"):
            del document[section]["sha256"]
    failures.extend(
        f"{key}: differs"
        for key in sorted(current.keys() | earlier.keys())
        if current.get(key) != earlier.get(key)
    )
    return failures


def load(path):
    return yaml.safe_load(path.read_text())


def file_entry(path):
    return {
        "path": str(path.relative_to(REPO_ROOT)),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def repository_document(spec_name="sage16-calibration.yaml"):
    """A calibrations document that agrees with the repository: a shipped ``sage16`` spec and the
    ``sage16-fit-core`` fit definition, with each searched parameter at the middle of its range and
    no variant."""
    spec_path = REPO_ROOT / "bench" / "mimic-bench" / "specs" / spec_name
    fit_path = spec_path.with_name("sage16-fit-core.yaml")
    spec = load_calibration_spec(spec_path, REPO_ROOT)
    fit = load_fit_definition(fit_path, spec)
    substeps = spec.substeps
    return {
        "model": spec.model,
        "substeps": (substeps.range or (substeps.fixed, substeps.fixed))[0],
        "simulation": spec.simulation,
        "tree_files": {"first": spec.box.first_file, "last": spec.box.last_file},
        "fit_definition": {"name": fit.name, "identity": fit.identity, **file_entry(fit_path)},
        "spec": file_entry(spec_path),
        "template": file_entry(spec.template),
        "parameter_ranges": file_entry(REPO_ROOT / "models" / spec.model / RANGES_FILENAME),
        "parameters": {p.name: (p.range[0] + p.range[1]) / 2 for p in spec.parameters.searched},
    }


class TestCalibrations(unittest.TestCase):
    def test_every_calibrations_file_agrees_with_the_repository(self):
        """The directory may hold no file: a benchmark parameter set is withdrawn when the tables
        its fit read are corrected, until the model is re-calibrated against them."""
        self.assertTrue(CALIBRATIONS_DIR.is_dir())
        for path in CALIBRATIONS:
            with self.subTest(file=path.name):
                document = load(path)
                self.assertEqual(calibration_failures(document, REPO_ROOT), [])
                self.assertRegex(path.stem, rf"^{re.escape(set_name(document))}(-r[0-9]+)?$")


class TestWithdrawn(unittest.TestCase):
    def test_a_re_recorded_file_changes_only_what_a_re_recording_may(self):
        """A file, current or withdrawn, whose ``re_records`` names a withdrawn file re-records that
        file's set (:func:`re_recording_failures`), so a changed receipt, parameter, best run or
        identity fails, and so does a spec digest changed with no ``receipts_spec``. No two current
        files record the same model, variant, simulation, substeps and fit definition."""
        for path in CALIBRATIONS + sorted((CALIBRATIONS_DIR / "withdrawn").glob("*.yaml")):
            current = load(path)
            if "re_records" not in current:
                continue
            with self.subTest(file=path.name):
                predecessor = CALIBRATIONS_DIR / "withdrawn" / current["re_records"]
                self.assertTrue(predecessor.is_file(), f"{predecessor} is not withdrawn")
                self.assertEqual(re_recording_failures(current, load(predecessor)), [])
        sets = [
            (set_name(document), document["fit_definition"]["name"])
            for document in map(load, CALIBRATIONS)
        ]
        self.assertEqual(len(sets), len(set(sets)))


class TestReleasedSpecs(unittest.TestCase):
    def test_each_pinned_spec_is_its_releases(self):
        for (release, path), pinned in RELEASED_SPECS.items():
            with self.subTest(release=release, path=path):
                shown = subprocess.run(
                    ["git", "show", f"{release}:{path}"], cwd=REPO_ROOT, capture_output=True
                )
                if shown.returncode != 0:
                    self.skipTest(f"this checkout cannot show {release}:{path}")
                self.assertEqual(hashlib.sha256(shown.stdout).hexdigest(), pinned["sha256"])
                self.assertEqual(sha256_without_store(shown.stdout), pinned["sha256_without_store"])


class TestKnownBad(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.good = repository_document()

    def test_the_document_built_from_the_repository_has_no_failure(self):
        """Each known-bad case below changes one entry of this document."""
        self.assertEqual(calibration_failures(self.good, REPO_ROOT), [])

    def failures(self, *keys, value):
        document = copy.deepcopy(self.good)
        node = document
        for key in keys[:-1]:
            node = node[key]
        node[keys[-1]] = value
        return calibration_failures(document, REPO_ROOT)

    def test_an_altered_sha256_in_each_file_section_is_named(self):
        for section in FILE_SECTIONS:
            with self.subTest(section=section):
                [failure] = self.failures(section, "sha256", value="0" * 64)
                self.assertTrue(failure.startswith(f"{section}.sha256"), failure)

    def test_a_path_that_is_not_the_specs_is_named(self):
        """The other file's real SHA-256 goes with its path, so the file check passes and the
        failure comes from the comparison with the spec's path."""
        for section, other in (
            ("template", "models/sage16/input/sage16_mini-millennium.yaml"),
            ("parameter_ranges", "models/sage26/parameter_ranges.yaml"),
        ):
            with self.subTest(section=section):
                document = copy.deepcopy(self.good)
                digest = hashlib.sha256((REPO_ROOT / other).read_bytes()).hexdigest()
                document[section] = {"path": other, "sha256": digest}
                [failure] = calibration_failures(document, REPO_ROOT)
                self.assertTrue(failure.startswith(f"{section}.path"), failure)

    def test_a_changed_identity_is_named(self):
        [failure] = self.failures("fit_definition", "identity", value="0" * 64)
        self.assertTrue(failure.startswith("fit_definition.identity"), failure)

    def test_a_name_other_than_the_fits_is_named(self):
        [failure] = self.failures("fit_definition", "name", value="sage16-fit-driver")
        self.assertTrue(failure.startswith("fit_definition.name"), failure)

    def test_a_spec_that_differs_from_the_released_one_beyond_its_store_entry_is_named(self):
        """The released spec is, in turn, the current one with another ``store:`` entry, and with
        another design seed."""
        path = self.good["spec"]["path"]
        data = (REPO_ROOT / path).read_bytes()
        elsewhere = data.replace(b"\nstore: ~", b"\n# Another comment.\nstore: elsewhere", 1)
        reseeded = data.replace(b"\n  seed: ", b"\n  seed: 1", 1)
        self.assertNotIn(data, (elsewhere, reseeded))
        for label, spec, expected in (
            ("store", elsewhere, []),
            ("seed", reseeded, ["receipts_spec.sha256_without_store"]),
        ):
            with self.subTest(label=label):
                pinned = {
                    "sha256": hashlib.sha256(spec).hexdigest(),
                    "sha256_without_store": sha256_without_store(spec),
                }
                document = {**self.good, "receipts_spec": {"release": "v0", **pinned}}
                failures = calibration_failures(document, REPO_ROOT, {("v0", path): pinned})
                self.assertEqual([failure.split(":")[0] for failure in failures], expected)

    def test_a_store_value_that_swallows_another_entry_is_named(self):
        """A block scalar in place of the store takes in the entries indented under it, and the
        bytes without the ``store:`` line are the released spec's."""
        path = self.good["spec"]["path"]
        data = without_store((REPO_ROOT / path).read_bytes())
        design2 = b"    - {name: design2"
        self.assertEqual(data.count(design2), 1)
        edited = data.replace(design2, b"store: |\n" + design2)
        self.assertEqual(sha256_without_store(edited), sha256_without_store(data))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for section in FILE_SECTIONS:
                target = root / self.good[section]["path"]
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((REPO_ROOT / self.good[section]["path"]).read_bytes())
            (root / path).write_bytes(edited)
            digest = hashlib.sha256(edited).hexdigest()
            pinned = {"sha256": "a" * 64, "sha256_without_store": sha256_without_store(data)}
            document = {**self.good, "receipts_spec": {"release": "v0", **pinned}}
            document["spec"] = {"path": path, "sha256": digest}
            with mock.patch(f"{__name__}.load_calibration_spec", side_effect=AssertionError):
                [failure] = calibration_failures(document, root, {("v0", path): pinned})
        self.assertTrue(failure.startswith("receipts_spec.sha256_without_store"), failure)

    def test_a_receipts_spec_that_is_not_a_pinned_release_is_named(self):
        """The case a recorded digest alone would pass: the spec is edited and the document's own
        digests are made to match it."""
        path = self.good["spec"]["path"]
        data = (REPO_ROOT / path).read_bytes()
        pinned = {"sha256": "a" * 64, "sha256_without_store": sha256_without_store(data)}
        released, good = {("v0", path): pinned}, {"release": "v0", **pinned}
        document = {**self.good, "receipts_spec": good}
        self.assertEqual(calibration_failures(document, REPO_ROOT, released), [])
        for label, receipts in (
            ("digest", {**good, "sha256_without_store": "0" * 64}),
            ("spec", {**good, "sha256": "0" * 64}),
            ("release", {**good, "release": "v9.9"}),
            ("no release", dict(pinned)),
            ("extra key", {**good, "note": "x"}),
        ):
            with self.subTest(label=label):
                document = {**self.good, "receipts_spec": receipts}
                [failure] = calibration_failures(document, REPO_ROOT, released)
                self.assertTrue(failure.startswith("receipts_spec:"), failure)

    def test_a_re_recording_that_changes_more_than_it_may_is_named(self):
        """The earlier document's receipts were made under the spec digest ``a``; each case edits a
        re-recording whose spec digest is ``b``."""
        earlier = copy.deepcopy(self.good)
        earlier["spec"]["sha256"] = "a" * 64
        current = copy.deepcopy(self.good)
        current["spec"]["sha256"] = "b" * 64
        receipts = {"release": "v0", "sha256": "a" * 64, "sha256_without_store": "c" * 64}
        self.assertEqual(re_recording_failures(current, earlier), ["spec: differs"])
        current["receipts_spec"] = receipts
        self.assertEqual(re_recording_failures(current, earlier), [])
        again = {**current, "spec": {**current["spec"], "sha256": "d" * 64}}
        self.assertEqual(re_recording_failures(again, current), [])
        for label, document, before in (
            (
                "receipts_spec.sha256",
                {**current, "receipts_spec": {**receipts, "sha256": "b" * 64}},
                earlier,
            ),
            (
                "receipts_spec",
                {**again, "receipts_spec": {**receipts, "sha256_without_store": "e" * 64}},
                current,
            ),
            ("spec", {**current, "spec": {**current["spec"], "path": "other.yaml"}}, earlier),
            ("parameters", {**current, "parameters": {}}, earlier),
        ):
            with self.subTest(label=label):
                [failure] = re_recording_failures(document, before)
                self.assertTrue(failure.startswith(f"{label}:"), failure)
        dropped = {key: value for key, value in again.items() if key != "receipts_spec"}
        self.assertIn("receipts_spec: dropped", re_recording_failures(dropped, current))

    def test_a_variant_or_options_that_are_not_the_templates_are_named(self):
        """The corrected ``sage16`` template sets ``PublishedRadioHeating`` to 1, which the shipped
        run file, the template of ``self.good``, lacks."""
        corrected = repository_document("sage16-corrected-calibration.yaml")
        template, read = REPO_ROOT / corrected["template"]["path"], load

        def edited(path):
            """The run file at ``path``, the corrected template with a ``rate_integration``."""
            run = read(path)
            if path == template:
                run["modules"]["rate_integration"] = {"scheme": "explicit"}
            return run

        def reordered(path):
            """The run file at ``path``, the corrected template with its phases reversed."""
            run = read(path)
            if path == template:
                run["modules"]["phases"] = dict(reversed(run["modules"]["phases"].items()))
            return run

        options = {"PublishedRadioHeating": 1}
        named = {"variant": "corrected"}
        recorded = {**corrected, **named, "options": options}
        for label, document, loader, expected in (
            ("recorded", recorded, load, []),
            ("modules", recorded, edited, ["modules.rate_integration"]),
            ("phase order", recorded, reordered, ["modules.phases"]),
            ("empty", {**self.good, "options": {}}, load, ["options"]),
            ("neither", corrected, load, ["options", "variant"]),
            ("no variant", {**corrected, "options": options}, load, ["variant"]),
            ("value", {**recorded, "options": {"PublishedRadioHeating": 0}}, load, ["options"]),
            ("shipped", {**self.good, **named, "options": options}, load, ["options", "variant"]),
        ):
            with self.subTest(label=label), mock.patch(f"{__name__}.load", loader):
                failures = calibration_failures(document, REPO_ROOT)
                self.assertEqual([failure.split(":")[0] for failure in failures], expected)

    def test_a_search_setting_that_is_not_a_departure_is_named(self):
        """The default swarm size for 12 searched parameters is 17."""
        settings = {"size": 17, "starts": 1, "start": 1}
        failures = self.failures("search_settings", value=settings)
        self.assertEqual(
            [failure.split(":")[0] for failure in failures],
            ["search_settings.size", "search_settings.start"],
        )

    def test_a_value_outside_its_range_and_a_substeps_outside_the_spec_are_named(self):
        [failure] = self.failures("parameters", "Yield", value=10.0)
        self.assertTrue(failure.startswith("parameters.Yield"), failure)
        [failure] = self.failures("substeps", value=60)
        self.assertTrue(failure.startswith("substeps"), failure)


if __name__ == "__main__":
    unittest.main()
