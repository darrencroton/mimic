"""The bench's extension points: the component registry, the extension loader and the reduction-side
contracts.

The core never names a statistic kind, a target kind or an error model: each is a component
registered under a unique name in the spec's own :class:`Registry` and written against a contract.
The contracts are the docstrings of the Protocol classes: :class:`StatisticKind` (with
:class:`ParseContext`, :class:`TargetNeeds`, :class:`Field` and :class:`ReduceContext`) here, and
the observation and training side in :mod:`mimic_bench.component_contracts`. The walk-through for
writing a component is "Extending the Calibration Instrument" in ``docs/DEVELOPER-GUIDE.md``.

This file is code of the reducer-set identity through its frozen digest in
:mod:`mimic_bench.code_versions`.
"""

from __future__ import annotations

import hashlib
import math
import os
import sys
import unicodedata
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any, Callable, Iterator, Mapping, NoReturn, Protocol, Sequence

import numpy as np

STATISTIC_KIND = "statistic kind"
TARGET_KIND = "target kind"
ERROR_MODEL = "error model"
TARGET_FUNCTION = "target function"
COLUMN_TRANSFORM = "column transform"
COMPONENT_TYPES = (STATISTIC_KIND, TARGET_KIND, ERROR_MODEL, TARGET_FUNCTION, COLUMN_TRANSFORM)
"""The five types of component a registry holds. Nothing is ordered by this tuple:
:meth:`Registry.names` gives one type's names, and :meth:`Registry.entries` every entry, in
registration order."""

STATISTIC_KIND_ATTRIBUTES = (
    "name",
    "parse",
    "snapshots",
    "properties",
    "raw_units",
    "declared_edges",
    "target_needs",
    "identity",
    "reduce",
    "output_space",
)
"""The attributes a statistic kind must have (:class:`StatisticKind`)."""

TARGET_KIND_ATTRIBUTES = ("name", "default", "provides", "parse", "model_coordinate", "observed")
"""The attributes a target kind must have (:class:`mimic_bench.component_contracts.TargetKind`)."""

ERROR_MODEL_ATTRIBUTES = ("name", "requires", "scales", "parse", "sigma")
"""The attributes an error model must have."""

COLUMN_TRANSFORM_ATTRIBUTES = ("columns",)
"""The attributes a column transform must have."""

LAYOUTS = ("bins", "snapshots")
""":attr:`TargetNeeds.layout`: one column per declared bin, or one column per snapshot."""

VALUE_SCALES = ("log10", "linear")
""":attr:`TargetNeeds.value_scale`: the scale of the statistic's training values."""

ROWS = ("one_per_column", "objects")
""":attr:`TargetNeeds.rows`: what one row of a table target holds."""


class ExtensionError(ValueError):
    """A component or extension file that the registry or the loader refuses."""


@dataclass(frozen=True)
class TargetNeeds:
    """What a statistic's columns are and what a target must supply for them.

    A target kind reads these, never the statistic kind's name.

    Attributes:
        layout: ``bins``, one column per declared bin (the kind's ``declared_edges`` is not None);
            or ``snapshots``, one column per snapshot (``declared_edges`` is None).
        value_scale: ``log10`` or ``linear``: the scale of the statistic's training values, its
            output space.
        rows: ``one_per_column``: a table target holds one row per column (a bin's row is the
            one whose coordinate lies in ``[low, high)``, the last bin closed, each bin holding
            exactly one centre; a snapshot's rows are those its ``matches`` names); or
            ``objects``: one row per object, which the target bins itself.

    Raises:
        ExtensionError: If a field is not one of :data:`LAYOUTS`, :data:`VALUE_SCALES` or
            :data:`ROWS`.
    """

    layout: str
    value_scale: str
    rows: str

    def __post_init__(self) -> None:
        for field, value, allowed in (
            ("layout", self.layout, LAYOUTS),
            ("value_scale", self.value_scale, VALUE_SCALES),
            ("rows", self.rows, ROWS),
        ):
            if value not in allowed:
                raise ExtensionError(
                    f"TargetNeeds.{field}: must be one of {', '.join(allowed)}, found {value!r}"
                )


@dataclass(frozen=True)
class Field:
    """One property of the statistic's galaxies at one snapshot, as the core hands it to
    ``reduce`` (the units boundary of :class:`StatisticKind`).

    Attributes:
        values: float64, read-only, one value per galaxy handed in, in :attr:`units`.
        unit_label: The label the run's output schema gives the property.
        units: The units of :attr:`values`: ``Msun`` for a converted mass, ``Msun/yr`` for a rate,
            or :attr:`unit_label` itself for a property passed unconverted.
        converted: True when the core brought the values to h-free units; False when they arrive
            as the run wrote them (a label the kind lists in ``raw_units``).
    """

    values: np.ndarray
    unit_label: str
    units: str
    converted: bool


@dataclass(frozen=True)
class ReduceContext:
    """What the core passes to a kind's ``reduce`` beside the fields.

    Attributes:
        volume: The comoving h-free volume the box's tree files cover, in Mpc^3: the spec's
            ``box_size^3 x n_files / total_files`` (Mpc/h)^3 divided by ``hubble_h^3``.
        hubble_h: The simulation's ``hubble_h`` (the run's agrees with it to a relative 1e-6).
        box_size: The simulation's box side as given, in Mpc/h.
        box_size_h_free: The box side in Mpc: ``box_size / hubble_h``.
        total_files: The number of tree files of the whole simulation box.
        redshifts: Each of the statistic's snapshots to its redshift (``1/a - 1``).
        edges: The model-space bin edges (the declared edges through the target kind's
            ``model_coordinate``, or as declared for a statistic without a target), or None for an
            unbinned statistic.
    """

    volume: float
    hubble_h: float
    box_size: float
    box_size_h_free: float
    first_file: int
    last_file: int
    total_files: int
    redshifts: Mapping[int, float]
    edges: tuple[float, ...] | None


class ParseContext(Protocol):
    """What a statistic kind's ``parse`` receives (the spec loader provides it).

    Every ``key`` is relative to the statistic's entry (``property``, ``bins.edges``); the refusal
    names the spec file and the full dotted key (``statistics[2].bins.edges[1]``). The helpers
    validate a value and refuse it in the loader's own words.

    Attributes:
        path: The dotted key of the statistic's entry, for example ``statistics[2]``.
    """

    path: str
    kind: str

    def refuse(self, key: str, message: str) -> NoReturn:
        """Raise the loader's ``CalibrationSpecError`` naming the file and ``path.key``."""

    def check_keys(
        self,
        entry: Mapping[str, Any],
        required: Sequence[str],
        optional: Sequence[str] = (),
        *,
        key: str = "",
    ) -> None:
        """Refuse a key of ``entry`` (the mapping at ``key``, the entry itself by default) that is
        neither required nor optional, then a required key that is absent."""

    def mapping(self, value: Any, key: str) -> dict:
        """``value`` if it is a mapping."""

    def sequence(self, value: Any, key: str, *, non_empty: bool = True) -> list:
        """``value`` if it is a list (non-empty unless ``non_empty`` is False)."""

    def pair(self, value: Any, key: str) -> tuple[float, float]:
        """``[low, high]``: two finite numbers with ``low < high``."""

    def one_line(self, value: Any, key: str) -> str:
        """``value`` stripped, if it is a non-empty string of one line."""

    def text(self, value: Any, key: str) -> str:
        """``value`` if it is a non-empty string."""

    def number(self, value: Any, key: str) -> float:
        """``value`` as a float if it is a finite number (not a boolean)."""

    def integer(self, value: Any, key: str, *, minimum: int) -> int:
        """``value`` if it is an integer (not a boolean) of at least ``minimum``."""

    def snapshots(self, value: Any, key: str, *, count: int | None = None) -> tuple[int, ...]:
        """A non-empty list of distinct snapshots the simulation has (exactly ``count`` of them
        when given), as a tuple in the spec's order."""

    def edges(self, value: Any, key: str) -> tuple[float, ...]:
        """``{edges: [...]}``, at least two strictly increasing finite numbers, as a tuple. A
        table target's check of the edges against its bin centres names the key read here."""

    def selection(self, value: Any, key: str) -> tuple[dict[str, Any], ...]:
        """A non-empty list of clauses in the grammar of a statistic's ``select``, in the
        canonical form :func:`mimic_bench.reduction.selection_mask` evaluates."""


class StatisticKind(Protocol):
    """A statistic kind: what one entry of the spec's ``statistics`` list is reduced to.

    It is registered with :meth:`Registry.register_statistic_kind` and has the attributes
    :data:`STATISTIC_KIND_ATTRIBUTES`; ``name`` is the value of a statistic's ``kind`` key. One
    shared instance serves every statistic of its kind, and the core calls ``reduce`` from several
    threads at once, so every method must be a pure function of its arguments.

    The core checks a kind's answers when the spec is loaded: ``snapshots`` valid for the
    simulation, ``properties`` and ``raw_units`` tuples of non-empty strings, ``declared_edges``
    None or strictly increasing, ``target_needs`` a :class:`TargetNeeds` whose ``layout`` is
    ``bins`` exactly when ``declared_edges`` is not None. A kind that breaks one is refused, and so
    is any exception but a ``ctx.refuse`` refusal that a method raises while the spec is loaded:
    each as an :class:`ExtensionError` naming the spec, the statistic and the file that registered
    the kind.

    The units boundary. The core hands ``reduce`` each property as a read-only float64 array of
    the statistic's galaxies at each snapshot, with its unit label from the run's
    ``metadata/output_schema.json``. Those are every galaxy (central, satellite and orphan alike),
    or, for a statistic with a ``select``, only the galaxies that satisfy it: the core applies the
    selection before the kind sees any array and does not tell the kind, so the kind's counts are
    of the selected galaxies while ``ctx.volume`` stays the box's. The mass labels (``Msun``,
    ``Msun/h``, ``1e10 Msun``, ``1e10 Msun/h``) are converted through Mimic's ``mass_to_msun`` at
    the run's own ``Hubble_h`` and arrive in ``Msun``; ``Msun/yr`` arrives as it is (already
    h-free); any other label arrives unconverted only when the kind lists it in ``raw_units``, and
    the kind then converts it itself (``ctx.hubble_h`` is there for it); a label neither known nor
    listed is refused, naming the property and the label.

    Whether the tree files read form a periodic volume is not known to the core: a kind that needs
    it states its assumption in its own documentation.
    """

    name: str

    def parse(self, entry: Mapping[str, Any], ctx: ParseContext) -> Any:
        """The definition of one ``statistics`` entry, a frozen value.

        ``entry`` holds every key but the loader's common ones
        (:data:`mimic_bench.calibration_spec.COMMON_STATISTIC_KEYS`), so a kind never sees one. A
        refusal goes through ``ctx.refuse(key, message)``, which raises the spec loader's
        ``CalibrationSpecError`` naming the spec file and the dotted key.
        """

    def snapshots(self, definition: Any) -> tuple[int, ...]:
        """The snapshots the statistic is computed at: a non-empty tuple of distinct integers, in
        the spec's order."""

    def properties(self, definition: Any) -> tuple[str, ...]:
        """The output fields it reads: a non-empty tuple of names."""

    def raw_units(self, definition: Any) -> tuple[str, ...]:
        """The unit labels it accepts unconverted (the units boundary above): a tuple, possibly
        empty."""

    def declared_edges(self, definition: Any) -> tuple[float, ...] | None:
        """Its bin edges as declared in the spec, a strictly increasing tuple of floats, or None
        for an unbinned statistic."""

    def target_needs(self, definition: Any) -> TargetNeeds:
        """The shape of its columns and the scale of its values, which a target reads instead of
        the kind's name."""

    def identity(self, definition: Any) -> Any:
        """Its model-side fields, as canonical JSON-able data (mappings with string keys, lists,
        strings, finite numbers, booleans, None).

        The core adds, for every statistic, its name, the kind's name, its ``snapshots``,
        ``raw_units``, the model-space edges, the volume with the box fields it came from and its
        ``select``, so a kind cannot leave them out.
        """

    def reduce(
        self,
        definition: Any,
        fields: Mapping[int, Mapping[str, Field]],
        ctx: ReduceContext,
    ) -> Mapping[str, Any]:
        """Its result for one run: a JSON-able mapping (numpy arrays and scalars allowed; NaN is
        written as null), stored as its entry in the reduction file.

        ``fields`` maps each of :meth:`snapshots` to a mapping from each of :meth:`properties` to a
        :class:`Field` (the units boundary above); ``ctx`` is a :class:`ReduceContext`. A value
        that cannot be reduced is refused by raising ``mimic_bench.reducers.ReductionError``; the
        core turns any other exception (``KeyboardInterrupt`` and ``MemoryError`` aside) into a
        ``ReductionError`` naming the statistic, the kind and the exception's type, and refuses a
        result that is not a mapping or does not serialise as JSON with NaN as null.
        """

    def output_space(self, definition: Any) -> str:
        """One line naming the units of its training values, for reports."""


@dataclass(frozen=True)
class Entry:
    """One registered component.

    Attributes:
        type: One of :data:`COMPONENT_TYPES`.
        name: Its unique name within the type (a column transform's is the statistic kind's).
        source: What registered it: a built-in module's name, or an extension file's path relative
            to the repository root.
    """

    type: str
    name: str
    component: Any
    source: str


DIRECT_SOURCE = "<direct registration>"
"""The :attr:`Entry.source` of a component registered outside :meth:`Registry.register_from`."""


class Registry:
    """The components one spec load may use, by type and unique name.

    One registry is built per spec load, never process-global: the built-in component modules
    (:mod:`mimic_bench.builtin_components`, in their fixed order) register first, then each
    extension file the spec's ``extensions`` list names, in spec order. It holds the five types of
    :data:`COMPONENT_TYPES`. The checks are structural: each ``register_*`` method checks a
    component's attributes and name, and a repeated name within one type is refused, naming both
    sources; the behavioural contracts (the Protocol classes here and in
    :mod:`mimic_bench.component_contracts`) are documented, not enforced. Each entry records the
    file that registered it (:attr:`Entry.source`).

    The file-split rule: a file that registers a statistic kind may register nothing else
    (:meth:`register_from`), so the reducer-set identity hashes only reduction-side files and a
    change to any other component never re-keys a stored reduction. It applies to the built-in
    modules too.
    """

    def __init__(self) -> None:
        self._entries: dict[str, dict[str, Entry]] = {kind: {} for kind in COMPONENT_TYPES}
        self._order: list[Entry] = []
        self._source: str | None = None

    # Registration.

    def register_statistic_kind(self, kind: Any) -> None:
        """Register a statistic kind under its ``name``.

        Raises:
            ExtensionError: If it lacks an attribute of :data:`STATISTIC_KIND_ATTRIBUTES`, its
                name is not a non-empty string, or the name is taken.
        """
        self._add(
            STATISTIC_KIND, self._named(kind, STATISTIC_KIND, STATISTIC_KIND_ATTRIBUTES), kind
        )

    def register_target_kind(self, kind: Any) -> None:
        """Register a target kind under its ``name``.

        Raises:
            ExtensionError: If it lacks an attribute of :data:`TARGET_KIND_ATTRIBUTES`, its
                ``default`` is not a boolean, it is a second default, or the name is taken.
        """
        name = self._named(kind, TARGET_KIND, TARGET_KIND_ATTRIBUTES)
        if not isinstance(kind.default, bool):
            raise ExtensionError(
                f"{self._where()}: target kind {name!r}: default must be a boolean, found "
                f"{kind.default!r}"
            )
        if kind.default:
            current = self._default_entry()
            if current is not None:
                raise ExtensionError(
                    f"{self._where()}: target kind {name!r} is a second default target kind "
                    f"({current.name!r}, registered by {current.source}, is already the default)"
                )
        self._add(TARGET_KIND, name, kind)

    def register_error_model(self, model: Any) -> None:
        """Register an error model under its ``name``.

        Raises:
            ExtensionError: If it lacks an attribute of :data:`ERROR_MODEL_ATTRIBUTES` or the
                name is taken.
        """
        self._add(ERROR_MODEL, self._named(model, ERROR_MODEL, ERROR_MODEL_ATTRIBUTES), model)

    def register_target_function(self, name: str, function: Callable[..., Any]) -> None:
        """Register a target function under ``name``.

        Raises:
            ExtensionError: If ``name`` is not a non-empty string, ``function`` is not callable,
                or the name is taken.
        """
        self._check_name(name, TARGET_FUNCTION)
        if not callable(function):
            raise ExtensionError(f"{self._where()}: target function {name!r} is not callable")
        self._add(TARGET_FUNCTION, name, function)

    def register_column_transform(self, statistic_kind: str, transform: Any) -> None:
        """Register the column transform of the statistic kind named ``statistic_kind``.

        Raises:
            ExtensionError: If ``statistic_kind`` is not a non-empty string, the transform lacks
                an attribute of :data:`COLUMN_TRANSFORM_ATTRIBUTES`, or the kind already has one.
        """
        self._check_name(statistic_kind, COLUMN_TRANSFORM)
        self._check_attributes(
            transform, COLUMN_TRANSFORM, statistic_kind, COLUMN_TRANSFORM_ATTRIBUTES
        )
        self._add(COLUMN_TRANSFORM, statistic_kind, transform)

    def register_from(self, source: str, register: Callable[[Registry], Any]) -> tuple[Entry, ...]:
        """Call ``register(self)``, recording ``source`` on every entry it adds.

        Returns:
            The entries added, in registration order.

        Raises:
            ExtensionError: If ``register`` adds nothing, or adds a statistic kind and a component
                of another type (the file-split rule), or a registration is refused.
        """
        if self._source is not None:
            raise ExtensionError(f"{source}: registered while {self._source} is registering")
        before = len(self._order)
        with self._registering(source):
            register(self)
        added = tuple(self._order[before:])
        if not added:
            raise ExtensionError(f"{source}: register(registry) registered nothing")
        types = {entry.type for entry in added}
        if STATISTIC_KIND in types and len(types) > 1:
            others = sorted(types - {STATISTIC_KIND})
            raise ExtensionError(
                f"{source}: registers a statistic kind beside other components "
                f"({', '.join(others)}); a file that registers a statistic kind may register "
                "nothing else, so the reducer-set identity hashes only reduction-side files"
            )
        return added

    # Lookup.

    def names(self, type: str) -> tuple[str, ...]:
        """The names registered under ``type``, in registration order."""
        return tuple(self._entries[type])

    def entry(self, type: str, name: str) -> Entry:
        """The entry of ``name`` under ``type``.

        Raises:
            ExtensionError: If no component of that type has that name, naming those that do.
        """
        try:
            return self._entries[type][name]
        except KeyError:
            known = ", ".join(self.names(type)) or "none"
            raise ExtensionError(
                f"no {type} named {name!r} is registered (registered: {known})"
            ) from None

    def has(self, type: str, name: str) -> bool:
        """Whether a component of ``type`` is registered under ``name``."""
        return name in self._entries[type]

    def statistic_kind(self, name: str) -> Any:
        """The statistic kind named ``name`` (:meth:`entry` raises if there is none)."""
        return self.entry(STATISTIC_KIND, name).component

    def target_kind(self, name: str) -> Any:
        """The target kind named ``name``."""
        return self.entry(TARGET_KIND, name).component

    def error_model(self, name: str) -> Any:
        """The error model named ``name``."""
        return self.entry(ERROR_MODEL, name).component

    def target_function(self, name: str) -> Callable[..., Any]:
        """The target function named ``name``."""
        return self.entry(TARGET_FUNCTION, name).component

    def default_target_kind(self) -> Any | None:
        """The target kind whose ``default`` is true, or None when none is registered."""
        entry = self._default_entry()
        return None if entry is None else entry.component

    def entries(self) -> tuple[Entry, ...]:
        """Every entry, in registration order."""
        return tuple(self._order)

    # Internals.

    @contextmanager
    def _registering(self, source: str) -> Iterator[None]:
        self._source = source
        try:
            yield
        finally:
            self._source = None

    def _where(self) -> str:
        return self._source or DIRECT_SOURCE

    def _default_entry(self) -> Entry | None:
        return next(
            (entry for entry in self._entries[TARGET_KIND].values() if entry.component.default),
            None,
        )

    def _check_name(self, name: Any, type: str) -> str:
        if not isinstance(name, str) or not name.strip():
            raise ExtensionError(
                f"{self._where()}: the {type} needs a non-empty string name, found {name!r}"
            )
        return name

    def _check_attributes(
        self, component: Any, type: str, name: str, attributes: Sequence[str]
    ) -> None:
        missing = [attribute for attribute in attributes if not hasattr(component, attribute)]
        if missing:
            raise ExtensionError(f"{self._where()}: {type} {name!r} lacks {', '.join(missing)}")

    def _named(self, component: Any, type: str, attributes: Sequence[str]) -> str:
        """The component's ``name`` once its attributes are checked."""
        name = self._check_name(getattr(component, "name", None), type)
        self._check_attributes(component, type, name, attributes)
        return name

    def _add(self, type: str, name: str, component: Any) -> None:
        existing = self._entries[type].get(name)
        if existing is not None:
            raise ExtensionError(
                f"{self._where()}: the {type} name {name!r} is already registered by "
                f"{existing.source}"
            )
        entry = Entry(type, name, component, self._where())
        self._entries[type][name] = entry
        self._order.append(entry)


# The loader.


def resolve_extension_path(repo_root: Path, relative: Any) -> Path:
    """The extension file a spec names, resolved and checked.

    Args:
        repo_root: The repository root the spec is loaded against.
        relative: The path as the spec gives it, relative to ``repo_root``.

    Returns:
        The resolved path (symlinks followed).

    Raises:
        ExtensionError: If the path is not a non-empty string, is absolute, cannot be resolved (an
            ``OSError`` or ``ValueError``, such as an embedded NUL), resolves outside the resolved
            repository root, is not an existing file, is not a ``.py`` file, has a component
            whose parent directory cannot be listed, or has a component that differs from the
            name on disk in case or Unicode normalisation (so the recorded source never depends
            on the spelling; :func:`_check_spelling`).
    """
    if not isinstance(relative, str) or not relative.strip():
        raise ExtensionError(f"expected a path relative to the repository root, found {relative!r}")
    try:
        if Path(relative).is_absolute():
            raise ExtensionError(f"{relative!r}: must be relative to the repository root")
        root = Path(repo_root).resolve()
        path = (root / relative).resolve()
        is_file = path.is_file()
    except (OSError, ValueError) as exc:
        if isinstance(exc, ExtensionError):
            raise
        raise ExtensionError(f"{relative!r}: not a usable path ({exc})") from exc
    if not path.is_relative_to(root):
        raise ExtensionError(f"{relative}: resolves to {path}, outside the repository root {root}")
    if not is_file:
        raise ExtensionError(f"{relative}: no such file ({path})")
    if path.suffix != ".py":
        raise ExtensionError(f"{relative}: not a .py file ({path})")
    _check_spelling(root, path, relative)
    return path


def _check_spelling(root: Path, path: Path, relative: str) -> None:
    """Refuse a path whose resolved components differ from the names on disk.

    A case-insensitive or normalising filesystem resolves ``EXT/Kind.py`` keeping the spelling it
    was given, so the identity key ``extension:<source>`` would depend on the spec's spelling. Each
    resolved component below the root must be among the names ``os.listdir`` gives for its parent;
    the message names the spelling on disk (:func:`listed_spelling`).

    Raises:
        ExtensionError: Naming the path as given, the resolved spelling it was compared with, and
            the spelling on disk; or a parent directory that cannot be listed.
    """
    parent = root
    found: list[str] = []
    mismatch = False
    for component in path.relative_to(root).parts:
        try:
            on_disk, listed = listed_spelling(parent, component)
        except UnlistableDirectoryError as exc:
            raise ExtensionError(f"{relative}: cannot list {parent} ({exc.strerror})") from exc
        mismatch = mismatch or not listed
        found.append(on_disk)
        parent = parent / on_disk
    if mismatch:
        resolved = path.relative_to(root).as_posix()
        raise ExtensionError(
            f"{relative} resolves to {resolved}, whose name on disk is {'/'.join(found)}; the "
            "path's components must match the names on disk exactly (in case and Unicode "
            "normalisation)"
        )


class UnlistableDirectoryError(OSError):
    """A directory :func:`listed_spelling` could not list (``os.listdir`` raised); it carries that
    error's ``errno`` and ``strerror``, the directory as its ``filename``, and the error as its
    ``__cause__``. Each caller decides what an unlistable parent means."""


def listed_spelling(parent: Path, component: str) -> tuple[str, bool]:
    """A path component's spelling in its parent directory's listing: the one caseless-spelling
    rule the extension loader (:func:`resolve_extension_path`) and the benchmark's canonical
    spelling (:func:`mimic_bench.benchmark.canonical_spelling`) share.

    The component is looked up among the names ``os.listdir(parent)`` gives: the component itself
    when listed; else the one listed name with the same canonical caseless form
    (:func:`_caseless`), which settles case and Unicode normalisation on a filesystem that ignores
    them; else (no such name, or several) the component as given.

    Args:
        parent: The directory whose listing is searched.
        component: One path component (a single name, no separator).

    Returns:
        ``(spelling, listed)``: the spelling to use, and whether ``component`` itself is among the
        listed names. ``listed`` is false whenever the spelling had to be looked up, including when
        no unique caseless match exists and the component is returned as given, so a caller that
        requires an exact spelling tests ``listed`` rather than comparing the spellings.

    Raises:
        UnlistableDirectoryError: ``parent`` cannot be listed.
    """
    try:
        names = os.listdir(parent)
    except OSError as exc:
        raise UnlistableDirectoryError(exc.errno, exc.strerror, str(parent)) from exc
    if component in names:
        return component, True
    wanted = _caseless(component)
    matches = [name for name in names if _caseless(name) == wanted]
    return (matches[0] if len(matches) == 1 else component), False


def _caseless(name: str) -> str:
    """A name's canonical caseless form (Unicode's canonical caseless match: NFD, case fold, NFD),
    equal for two spellings that differ only in case or in Unicode normalisation."""
    return unicodedata.normalize("NFD", unicodedata.normalize("NFD", name).casefold())


def load_extension_file(registry: Registry, repo_root: Path, relative: Any) -> tuple[str, str]:
    """Load one extension file into ``registry``.

    An extension file is a Python file inside the repository, named relative to the repository root
    by the spec's top-level ``extensions: [path, ...]``, that defines ``register(registry)``. Its
    path is resolved and checked (:func:`resolve_extension_path`), so the recorded source, and with
    it the identity key, never depends on how the spec spells it. The SHA-256 is of the very bytes
    executed, into a fresh module object (never through the import system); while the file
    executes, its module is in ``sys.modules`` under a unique private name, so a frozen dataclass
    declared under ``from __future__ import annotations`` works. The file may import the standard
    library, numpy, scipy and ``mimic_bench``, and nothing else: the loader does not police
    imports, and the SHA-256 covers only the file's own bytes, so the identity would not follow
    anything else it imports.

    Args:
        registry: The spec load's registry; the file's components are added to it.
        repo_root: The repository root.
        relative: The file's path relative to ``repo_root``, as the spec gives it.

    Returns:
        ``(source, sha256)``: the file's resolved path relative to the resolved repository root
        (POSIX form; every entry it registered records it as its source) and the SHA-256 of the
        bytes executed.

    Raises:
        ExtensionError: Naming the file, if its path is refused, it cannot be read, executing it or
            its ``register`` raises (``SystemExit`` included; only ``KeyboardInterrupt`` and
            ``MemoryError`` pass through), it has no callable ``register``, or it registers nothing
            or breaks the file-split rule.
    """
    path = resolve_extension_path(repo_root, relative)
    source = path.relative_to(Path(repo_root).resolve()).as_posix()
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise ExtensionError(f"{source}: cannot read the extension file ({exc.strerror})") from exc
    digest = hashlib.sha256(data).hexdigest()
    name = f"_mimic_bench_extension_{uuid.uuid4().hex}"
    module = ModuleType(name)
    module.__file__ = str(path)
    sys.modules[name] = module
    try:
        try:
            exec(compile(data, str(path), "exec"), module.__dict__)  # noqa: S102 (the contract)
        except (KeyboardInterrupt, MemoryError):
            raise
        except BaseException as exc:  # SystemExit too: any exception refuses the file
            raise ExtensionError(
                f"{source}: executing the extension file raised {type(exc).__name__}: {exc}"
            ) from exc
        register = module.__dict__.get("register")
        if not callable(register):
            raise ExtensionError(f"{source}: defines no callable register(registry)")
        try:
            registry.register_from(source, register)
        except ExtensionError as exc:
            if str(exc).startswith(f"{source}: "):
                raise  # the registry's own refusal, which already names the file
            raise ExtensionError(f"{source}: {exc}") from exc
        except (KeyboardInterrupt, MemoryError):
            raise
        except BaseException as exc:  # SystemExit too
            raise ExtensionError(
                f"{source}: register(registry) raised {type(exc).__name__}: {exc}"
            ) from exc
    finally:
        sys.modules.pop(name, None)
    return source, digest


def is_strictly_increasing(values: Sequence[float]) -> bool:
    """Whether ``values`` are at least two finite numbers, each above the one before it."""
    numbers = list(values)
    return (
        len(numbers) >= 2
        and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in numbers)
        and all(math.isfinite(v) for v in numbers)
        and all(b > a for a, b in zip(numbers[:-1], numbers[1:], strict=True))
    )
