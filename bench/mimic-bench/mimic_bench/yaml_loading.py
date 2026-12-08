"""The bench's strict YAML loader, and the scales a parameter may be sampled in.

Every YAML file the bench reads as data (a calibration spec, a package's parameter metadata, a fit
or check definition) is read with :class:`CoreSchemaLoader`, a safe loader whose scalars resolve by
the YAML 1.2 core schema, not PyYAML's YAML 1.1 default: ``063`` is the integer 63 (not octal),
``1e-2`` and ``1.0e1`` are floats, only ``true``/``false`` (in any of the cases ``true``, ``True``,
``TRUE``) are booleans, and ``yes``, ``on`` or a date stay strings. A repeated key in one mapping,
or a key that is not a scalar, raises :class:`SpecError` naming the key and its line, rather than
being a silent override. Each reader catches it and refuses the file with its own error.
"""

from __future__ import annotations

import math
import re

import yaml

SCALES = ("log", "linear")
"""The scales a parameter may be sampled in."""


def is_number(value: object) -> bool:
    """True for a finite int or float; a boolean is not a number."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


class SpecError(ValueError):
    """A YAML mapping with a repeated or non-scalar key; the message names the key and line."""


class CoreSchemaLoader(yaml.SafeLoader):
    """A safe YAML loader with the YAML 1.2 core schema's scalars that rejects a repeated key."""

    yaml_implicit_resolvers: dict = {}

    def construct_yaml_int(self, node: yaml.ScalarNode) -> int:
        """Build a core-schema integer: decimal (leading zeros allowed), ``0o`` octal or ``0x``."""
        text = self.construct_scalar(node)
        if text.startswith(("0o", "0x")):
            return int(text[2:], 8 if text[1] == "o" else 16)
        return int(text, 10)

    def construct_yaml_float(self, node: yaml.ScalarNode) -> float:
        """Build a core-schema float, ``.inf`` and ``.nan`` included."""
        text = self.construct_scalar(node).lower()
        if text.endswith(".inf"):
            return -math.inf if text.startswith("-") else math.inf
        return math.nan if text == ".nan" else float(text)

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict:
        """Build a mapping, raising :class:`SpecError` when a key is not a scalar or repeats."""
        seen = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=True)
            if isinstance(key, (list, dict)):
                raise SpecError(
                    f"{key!r}: a mapping key must be a scalar (line {key_node.start_mark.line + 1})"
                )
            if key in seen:
                raise SpecError(
                    f"{key}: key is repeated in one mapping (line {key_node.start_mark.line + 1})"
                )
            seen.add(key)
        return super().construct_mapping(node, deep)


for _tag, _pattern, _first in (
    ("null", r"~|null|Null|NULL|", ["~", "n", "N", ""]),
    ("bool", r"true|True|TRUE|false|False|FALSE", list("tTfF")),
    ("int", r"[-+]?[0-9]+|0o[0-7]+|0x[0-9a-fA-F]+", list("-+0123456789")),
    (
        "float",
        r"[-+]?(\.[0-9]+|[0-9]+(\.[0-9]*)?)([eE][-+]?[0-9]+)?|[-+]?\.(inf|Inf|INF)|\.(nan|NaN|NAN)",
        list("-+.0123456789"),
    ),
):
    CoreSchemaLoader.add_implicit_resolver(
        f"tag:yaml.org,2002:{_tag}", re.compile(f"^(?:{_pattern})$"), _first
    )
CoreSchemaLoader.add_constructor("tag:yaml.org,2002:int", CoreSchemaLoader.construct_yaml_int)
CoreSchemaLoader.add_constructor("tag:yaml.org,2002:float", CoreSchemaLoader.construct_yaml_float)
