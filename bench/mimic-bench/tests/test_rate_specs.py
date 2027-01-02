"""The shipped specs of the rate packages, ``specs/sage16rate-calibration.yaml`` and
``specs/sage26rate-calibration.yaml``, against the parent spec each follows and its package's
``parameter_ranges.yaml``.

Each spec takes its parent's statistics, box and seed, holds ``SubSteps`` at 10 and takes the
parent's fit definitions and held-back check, which load against it.
"""

import os
import sys
import unittest
from unittest import mock

import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import BENCH_DIR, REPO_ROOT  # noqa: E402
from mimic_bench.calibration_spec import (  # noqa: E402
    STORE_ENV,
    DesignSet,
    Substeps,
    load_calibration_spec,
)
from mimic_bench.fit_definition import (  # noqa: E402
    load_check_definition,
    load_fit_definition,
)
from mimic_bench.metadata import read_parameter_ranges  # noqa: E402

SPECS = BENCH_DIR / "specs"

SAGE16_SETS = (
    DesignSet("design", 1280),
    DesignSet("validation", 256),
    DesignSet("pilot", 128),
    DesignSet("design2", 1280),
    DesignSet("validation2", 256),
)

SAGE26RATE_SETS = (
    DesignSet("design", 1280),
    DesignSet("validation", 256),
    DesignSet("pilot", 128),
)

PACKAGES = {
    "sage16rate": {
        "parent": "sage16-calibration.yaml",
        "definitions": (
            (load_fit_definition, "sage16-fit-core.yaml"),
            (load_fit_definition, "sage16-fit-driver.yaml"),
            (load_check_definition, "sage16-check-heldback.yaml"),
        ),
        "sets": SAGE16_SETS,
        "held": ("GlobalBaryonFraction", "RecycleFraction"),
    },
    "sage26rate": {
        "parent": "sage26-millennium-calibration.yaml",
        "definitions": (
            (load_fit_definition, "sage26-millennium-fit-core.yaml"),
            (load_fit_definition, "sage26-millennium-fit-driver.yaml"),
            (load_check_definition, "sage26-millennium-check-heldback.yaml"),
        ),
        "sets": SAGE26RATE_SETS,
        "held": (
            "GlobalBaryonFraction",
            "Reionization_z0",
            "Reionization_zr",
            "FFBMaxMassLoading",
            "EnergySN",
            "EtaSN",
            "RecycleFraction",
        ),
    },
}
"""For each rate package: its spec's parent, the parent's definition files, its design sets and
the parameters its ranges hold, in the ranges' order."""


def load(name: str):
    """The shipped spec ``name`` with no store override, and its YAML as read."""
    path = SPECS / name
    with mock.patch.dict(os.environ):
        os.environ.pop(STORE_ENV, None)
        spec = load_calibration_spec(path, REPO_ROOT)
    return spec, yaml.safe_load(path.read_text())


class TestRateSpecs(unittest.TestCase):
    """Both rate specs, one subtest per package."""

    def each(self):
        for model, expected in PACKAGES.items():
            with self.subTest(model=model):
                spec, raw = load(f"{model}-calibration.yaml")
                yield model, expected, spec, raw

    def test_the_parents_fits_and_check_load_against_the_spec(self):
        for _, expected, spec, _ in self.each():
            for loader, name in expected["definitions"]:
                with self.subTest(definition=name):
                    self.assertTrue(loader(SPECS / name, spec).statistics)

    def test_statistics_box_and_seed_are_the_parents(self):
        for model, expected, spec, raw in self.each():
            parent, parent_raw = load(expected["parent"])
            self.assertEqual(spec.model, model)
            self.assertEqual(spec.simulation, parent.simulation)
            self.assertEqual(
                spec.template, REPO_ROOT / f"models/{model}/input/{model}_millennium.yaml"
            )
            for key in ("statistics", "box"):
                self.assertEqual(raw[key], parent_raw[key])
            self.assertEqual(spec.statistics, parent.statistics)
            self.assertEqual(spec.box, parent.box)
            self.assertEqual(spec.design.seed, parent.design.seed)

    def test_searched_parameters_are_the_packages_with_no_override_or_switch(self):
        for model, _, spec, raw in self.each():
            self.assertEqual(raw["parameters"], {"from_metadata": True, "overrides": []})
            self.assertEqual(raw["switches"], {})
            ranges = read_parameter_ranges(REPO_ROOT / "models" / model, spec.template)
            self.assertEqual(
                [(p.name, p.range, p.scale) for p in spec.parameters.searched],
                [(p.name, p.range, p.scale) for p in ranges if p.searched],
            )

    def test_substeps_is_held_at_10_and_the_sets_are_as_declared(self):
        for _, expected, spec, _ in self.each():
            self.assertEqual(spec.substeps, Substeps(10, None, None))
            self.assertEqual(spec.design.sets, expected["sets"])

    def test_the_held_parameters_are_the_ones_the_ranges_hold(self):
        for model, expected, spec, _ in self.each():
            ranges = read_parameter_ranges(REPO_ROOT / "models" / model, spec.template)
            self.assertEqual(tuple(p.name for p in spec.parameters.held), expected["held"])
            self.assertEqual(tuple(p.name for p in ranges if not p.searched), expected["held"])
        spec, _ = load("sage26rate-calibration.yaml")
        held = {p.name: p.default for p in spec.parameters.held}
        self.assertEqual(held["FFBMaxMassLoading"], 4.0)


if __name__ == "__main__":
    unittest.main()
