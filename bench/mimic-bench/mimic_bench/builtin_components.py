"""The built-in component modules, in the fixed order every registry is built from.

Every spec load builds its registry (:class:`mimic_bench.extensions.Registry`) by calling, in the
order of :data:`MODULES`, each module's ``register(registry)``, then each extension file the spec
names. Each module records its name as the source of what it registers, and keeps the file-split
rule of :mod:`mimic_bench.extensions`. A module that adds built-in components is added to
:data:`MODULES`. This file is not hashed into the reducer-set identity (the modules it lists that
decide a reduction are hashed themselves).

Usage:
    registry = Registry()
    register_builtins(registry)
"""

from __future__ import annotations

from types import ModuleType

from mimic_bench import error_models, statistic_columns, statistic_kinds, target_kinds
from mimic_bench.extensions import Registry

MODULES: tuple[ModuleType, ...] = (statistic_kinds, target_kinds, error_models, statistic_columns)
"""The built-in component modules, in registration order."""


def register_builtins(registry: Registry) -> None:
    """Register every built-in component into ``registry``, module by module, in order.

    Raises:
        ExtensionError: If a module breaks a registration rule (a programming error).
    """
    for module in MODULES:
        registry.register_from(module.__name__, module.register)
