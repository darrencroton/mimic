"""The calibrations files (``bench/calibrations/*.yaml``): each agrees with the repository files it
records. The test reads repository files only, never the run store."""

import copy
import hashlib
import os
import sys
import unittest

import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import REPO_ROOT  # noqa: E402
from mimic_bench.calibration_spec import load_calibration_spec  # noqa: E402
from mimic_bench.fit_definition import load_fit_definition  # noqa: E402
from mimic_bench.metadata import RANGES_FILENAME  # noqa: E402

CALIBRATIONS_DIR = REPO_ROOT / "bench" / "calibrations"
CALIBRATIONS = sorted(CALIBRATIONS_DIR.glob("*.yaml"))
FILE_SECTIONS = ("fit_definition", "spec", "template", "parameter_ranges")


def calibration_failures(document, repo_root):
    """What is wrong with a calibrations document (as the YAML loader returns it) against the files
    under ``repo_root``: each entry starts with the section or key at fault."""
    failures = []
    for section in FILE_SECTIONS:
        path = repo_root / document[section]["path"]
        if not path.is_file():
            failures.append(f"{section}.path: {path} does not exist")
        elif hashlib.sha256(path.read_bytes()).hexdigest() != document[section]["sha256"]:
            failures.append(f"{section}.sha256: differs from {path}")
    if failures:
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
    return failures


def load(path):
    return yaml.safe_load(path.read_text())


def file_entry(path):
    return {
        "path": str(path.relative_to(REPO_ROOT)),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def repository_document():
    """A calibrations document that agrees with the repository: the shipped ``sage16`` spec and its
    ``sage16-fit-core`` fit definition, with each searched parameter at the middle of its range."""
    spec_path = REPO_ROOT / "bench" / "mimic-bench" / "specs" / "sage16-calibration.yaml"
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
                self.assertEqual(calibration_failures(load(path), REPO_ROOT), [])


class TestWithdrawn(unittest.TestCase):
    def test_a_re_recorded_file_differs_from_its_predecessor_only_in_comment_level_digests(self):
        """A current file whose ``re_records`` names a withdrawn file re-records that file's set:
        everything but ``re_records`` and the digests of the template, the parameter ranges and the
        fit definition's file is equal, so a changed receipt, parameter, best run, identity or spec
        digest fails. No two current files record the same model, simulation, substeps and fit
        definition."""
        comment_level = ("template", "parameter_ranges", "fit_definition")
        for path in CALIBRATIONS:
            current = load(path)
            previous = current.pop("re_records", None)
            if previous is None:
                continue
            with self.subTest(file=path.name):
                predecessor = CALIBRATIONS_DIR / "withdrawn" / previous
                self.assertTrue(predecessor.is_file(), f"{predecessor} is not withdrawn")
                earlier = load(predecessor)
                earlier.pop("re_records", None)
                for section in comment_level:
                    del current[section]["sha256"], earlier[section]["sha256"]
                self.assertEqual(current, earlier)
        sets = [
            (document["model"], document["simulation"], document["substeps"])
            + (document["fit_definition"]["name"],)
            for document in map(load, CALIBRATIONS)
        ]
        self.assertEqual(len(sets), len(set(sets)))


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

    def test_a_value_outside_its_range_and_a_substeps_outside_the_spec_are_named(self):
        [failure] = self.failures("parameters", "Yield", value=10.0)
        self.assertTrue(failure.startswith("parameters.Yield"), failure)
        [failure] = self.failures("substeps", value=60)
        self.assertTrue(failure.startswith("substeps"), failure)


if __name__ == "__main__":
    unittest.main()
