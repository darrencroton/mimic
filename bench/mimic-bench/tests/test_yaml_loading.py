"""The strict YAML loader: YAML 1.2 core-schema scalars, and a repeated or non-scalar key refused.

Every YAML file the bench reads as data is read with :class:`CoreSchemaLoader`; these tests drive
it directly on small documents (the readers' own refusals of what it raises are tested with each
reader).
"""

import math
import os
import sys
import unittest

import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mimic_bench.yaml_loading import SCALES, CoreSchemaLoader, SpecError  # noqa: E402


def load(text: str):
    """``text`` read with the strict loader."""
    return yaml.load(text, Loader=CoreSchemaLoader)


class TestYamlCoreSchema(unittest.TestCase):
    """Scalars resolve by the YAML 1.2 core schema, not PyYAML's YAML 1.1 default."""

    def test_a_zero_padded_integer_is_decimal(self):
        """``063`` is 63 (YAML 1.1 reads it as octal 51); ``0o17`` and ``0x1F`` are octal and
        hexadecimal."""
        self.assertEqual(load("snapshot: 063\n"), {"snapshot": 63})
        self.assertEqual(load("a: 0o17\nb: 0x1F\n"), {"a": 15, "b": 31})

    def test_exponent_floats_without_a_point_or_sign_are_floats(self):
        """``1e-2`` and ``1.0e1`` are numbers (YAML 1.1 reads both as strings)."""
        self.assertEqual(load("low: 1e-2\nhigh: 1.0e1\n"), {"low": 0.01, "high": 10.0})

    def test_only_true_and_false_are_booleans(self):
        """``yes``, ``on`` and ``y`` stay strings; ``true`` in any of its three cases is a bool."""
        for word in ("yes", "on", "y"):
            with self.subTest(word=word):
                self.assertEqual(load(f"flag: {word}\n"), {"flag": word})
        for word in ("true", "True", "TRUE"):
            with self.subTest(word=word):
                self.assertIs(load(f"flag: {word}\n")["flag"], True)

    def test_infinities_and_nan_are_floats(self):
        """``.inf``, ``-.inf`` and ``.nan`` are the IEEE values, for a reader to refuse."""
        document = load("a: .inf\nb: -.Inf\nc: .nan\n")
        self.assertEqual((document["a"], document["b"]), (math.inf, -math.inf))
        self.assertTrue(math.isnan(document["c"]))

    def test_a_repeated_key_is_refused_naming_it_and_its_line(self):
        """A key repeated in one mapping is an error, not a silent override."""
        with self.assertRaisesRegex(SpecError, r"model: key is repeated in one mapping \(line 3\)"):
            load("model: a\nsimulation: b\nmodel: c\n")

    def test_a_non_scalar_key_is_refused_naming_it(self):
        """A sequence used as a mapping key is an error."""
        with self.assertRaisesRegex(SpecError, r"\['a', 'b'\]: a mapping key must be a scalar"):
            load("? [a, b]\n: 1\n")

    def test_the_scales_are_log_and_linear(self):
        self.assertEqual(SCALES, ("log", "linear"))


if __name__ == "__main__":
    unittest.main()
