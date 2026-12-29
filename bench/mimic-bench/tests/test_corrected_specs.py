"""The specs and templates of sage16 and sage26 with their optional corrections switched on.

``specs/sage16-corrected-calibration.yaml`` and ``specs/sage26-corrected-calibration.yaml`` differ
from the specs they are made from only in the template, the added switches and the range of
``RadioModeEfficiency``, and the original specs' fit and check definitions load against them with
the identities they have against the originals. Each template is its source with the parameters
added and nothing else changed but the header comment.
"""

import dataclasses
import os
import sys
import unittest
from unittest import mock

import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import BENCH_DIR, REPO_ROOT  # noqa: E402
from mimic_bench.calibration_spec import (  # noqa: E402
    HELD_SWITCH,
    STORE_ENV,
    Override,
    load_calibration_spec,
)
from mimic_bench.fit_definition import (  # noqa: E402
    load_check_definition,
    load_fit_definition,
)

SPECS = BENCH_DIR / "specs"
TEMPLATES = SPECS / "templates"
RADIO = "RadioModeEfficiency"

MODELS = {
    "sage16": {
        "spec": SPECS / "sage16-corrected-calibration.yaml",
        "original": SPECS / "sage16-substeps-calibration.yaml",
        "template": TEMPLATES / "sage16_millennium-corrected.yaml",
        "source": REPO_ROOT / "models/sage16/input/sage16_millennium.yaml",
        "added": {"PublishedRadioHeating": 1},
        "range": (0.0016, 2.0),
        "fits": ("sage16-fit-core.yaml", "sage16-fit-driver.yaml"),
        "check": "sage16-check-heldback.yaml",
    },
    "sage26": {
        "spec": SPECS / "sage26-corrected-calibration.yaml",
        "original": SPECS / "sage26-millennium-calibration.yaml",
        "template": TEMPLATES / "sage26_millennium-corrected.yaml",
        "source": TEMPLATES / "sage26_millennium-fixed.yaml",
        "added": {"PublishedRadioHeating": 1, "FFBMaxMassLoading": 4.0},
        "range": (0.001168, 1.46),
        "fits": ("sage26-millennium-fit-core.yaml", "sage26-millennium-fit-driver.yaml"),
        "check": "sage26-millennium-check-heldback.yaml",
    },
}


def load(path):
    """The spec at ``path`` loaded against this repository, with no store from the environment."""
    with mock.patch.dict(os.environ):
        os.environ.pop(STORE_ENV, None)
        return load_calibration_spec(path, REPO_ROOT)


def body_lines(path):
    """A YAML file's lines below its leading comment block."""
    lines = path.read_text().splitlines()
    start = next(i for i, line in enumerate(lines) if not line.startswith("#"))
    return lines[start:]


class TestCorrectedTemplates(unittest.TestCase):
    def test_only_the_added_parameters_differ_from_the_source(self):
        """Below the header comment the template is its source, line for line, with one line added
        for each new parameter, inside ``modules.parameters``."""
        for model, case in MODELS.items():
            with self.subTest(model=model):
                lines = body_lines(case["template"])
                for name in case["added"]:
                    [added] = [line for line in lines if line.lstrip().startswith(f"{name}:")]
                    lines.remove(added)
                self.assertEqual(lines, body_lines(case["source"]))
                template = yaml.safe_load(case["template"].read_text())
                source = yaml.safe_load(case["source"].read_text())
                parameters = template["modules"]["parameters"]
                for name, value in case["added"].items():
                    self.assertEqual(parameters.pop(name), value)
                self.assertEqual(template, source)


class TestCorrectedSpecs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.specs = {model: load(case["spec"]) for model, case in MODELS.items()}
        cls.originals = {model: load(case["original"]) for model, case in MODELS.items()}

    def test_the_yaml_differs_only_in_template_switches_and_one_range(self):
        for model, case in MODELS.items():
            with self.subTest(model=model):
                mine = yaml.safe_load(case["spec"].read_text())
                theirs = yaml.safe_load(case["original"].read_text())
                self.assertEqual(mine.pop("template"), str(case["template"].relative_to(REPO_ROOT)))
                del theirs["template"]
                for name, value in case["added"].items():
                    self.assertNotIn(name, theirs["switches"])
                    self.assertEqual(mine["switches"].pop(name), value)
                self.assertEqual(
                    mine["parameters"].pop("overrides"),
                    [{"name": RADIO, "range": list(case["range"]), "scale": "log"}],
                )
                self.assertEqual(theirs["parameters"].pop("overrides"), [])
                self.assertEqual(mine, theirs)

    def test_what_loads_differs_only_as_declared(self):
        for model, case in MODELS.items():
            with self.subTest(model=model):
                spec, original = self.specs[model], self.originals[model]
                self.assertEqual(spec.template, case["template"])
                different = {"source", "template", "switches", "parameters", "held_fixed"}
                for field in dataclasses.fields(spec):
                    if field.compare and field.name not in different:
                        self.assertEqual(
                            getattr(spec, field.name), getattr(original, field.name), field.name
                        )
                switches = {switch.name: switch.value for switch in spec.switches}
                for switch in original.switches:
                    self.assertEqual(switches.pop(switch.name), switch.value)
                self.assertEqual(switches, case["added"])
                added_held = [h for h in spec.held_fixed if h not in original.held_fixed]
                self.assertEqual(
                    {(h.key.rpartition(".")[2], h.value, h.reason) for h in added_held},
                    {(name, value, HELD_SWITCH) for name, value in case["added"].items()},
                )
                self.assertEqual(
                    [h for h in spec.held_fixed if h not in added_held], list(original.held_fixed)
                )
                self.assertEqual(spec.parameters.held, original.parameters.held)
                self.assertEqual(
                    spec.parameters.overrides, (Override(RADIO, case["range"], "log"),)
                )
                for mine, theirs in zip(
                    spec.parameters.searched, original.parameters.searched, strict=True
                ):
                    if mine.name == RADIO:
                        self.assertEqual((mine.range, mine.scale), (case["range"], "log"))
                        self.assertEqual(
                            dataclasses.replace(mine, range=theirs.range, scale=theirs.scale),
                            theirs,
                        )
                    else:
                        self.assertEqual(mine, theirs)

    def test_the_fits_and_check_keep_their_identities(self):
        for model, case in MODELS.items():
            definitions = [(load_fit_definition, name) for name in case["fits"]]
            definitions.append((load_check_definition, case["check"]))
            for loader, name in definitions:
                with self.subTest(model=model, definition=name):
                    mine = loader(SPECS / name, self.specs[model])
                    theirs = loader(SPECS / name, self.originals[model])
                    self.assertEqual(mine.identity, theirs.identity)


if __name__ == "__main__":
    unittest.main()
