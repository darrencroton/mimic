"""The designs the store holds: provenance, set names, proposed sets and their checks.

A design set's name must match :data:`SET_NAME_PATTERN` in full (one path component of ASCII
letters, digits, ``.``, ``_`` and ``-``, starting with a letter or digit, at most 64 characters);
any other name is refused before any file is written.

Proposed sets. Besides the spec's own Sobol sets, the store holds *proposed* sets: rows at points
an analysis chose (:func:`mimic_bench.design.proposed_design`), stored once by
:func:`store_proposed_design` and never overwritten. Every reader of a stored set (the ``run``
command, :func:`mimic_bench.training.training_data`, ``emulate --validate``) goes through one
resolver, :func:`stored_design`: a spec set is rebuilt and compared with its stored CSV; any other
name must be a stored proposed set whose CSV still hashes as recorded and whose every row the
current spec maps from its unit coordinates to the stored values, bit for bit.

Design mappings. A set's ``<set>.json`` records its design mapping
(:data:`mimic_bench.design.MAPPINGS`) as ``mapping`` when it is not 1, so a mapping-1 file is
byte for byte what the store wrote before mappings were versioned; :func:`recorded_mapping` reads
it, and every reader rebuilds or recomputes a stored set under its own mapping, so a stored set
keeps its run keys. A new set takes :data:`mimic_bench.design.MAPPING_VERSION`, and its JSON is
written before its CSV, so an interrupted store never leaves a mapping-2 CSV without its JSON (a
CSV alone is read as mapping 1); the next store call writes the CSV a JSON left alone records.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping

import numpy as np
import scipy
from mimic_bench import store_files
from mimic_bench.calibration_spec import CalibrationSpec
from mimic_bench.design import (
    MAPPINGS,
    SUBSTEPS_DRAWN_COLUMN,
    SobolDesign,
    SobolDesignError,
    cell_text,
    parse_sobol_design,
    proposed_cells,
    refuse_spec_set_name,
    same_design,
    sobol_columns,
    sobol_design,
    sobol_design_text,
    sobol_seed,
    spec_set_names,
    with_keep,
)
from mimic_bench.provenance import sha256_bytes
from mimic_bench.store_files import (
    DESIGNS,
    StoreLock,
    StoreManifest,
    _canonical,
    _write_atomic,
    _write_json,
    write_atomic,
)

SET_NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
"""What a design set's name must match in full (``re.fullmatch``): it names files in
``designs/``. The ASCII-only class excludes newlines, control characters and Unicode
normalization variants."""


# The design in the store.


def design_provenance(spec: CalibrationSpec, set_name: str, mapping: int = 1) -> dict[str, Any]:
    """A design set's provenance: seed, set index, size, the scipy and numpy that built it, and
    its design mapping when it is not 1."""
    index = [entry.name for entry in spec.design.sets].index(set_name)
    provenance = {
        "set": set_name,
        "seed": sobol_seed(spec, set_name),
        "design_seed": spec.design.seed,
        "set_index": index,
        "size": spec.design.sets[index].size,
        "scipy": scipy.__version__,
        "numpy": np.__version__,
    }
    if mapping != 1:
        provenance["mapping"] = mapping
    return provenance


def recorded_mapping(store: Path, set_name: str) -> int | None:
    """The design mapping a stored set records: the ``mapping`` of ``designs/<set>.json`` (1 when
    it has none, or cannot be read: each reader refuses an unreadable file itself), 1 when only
    the CSV is stored, and None when neither is.

    Raises:
        SobolDesignError: If the JSON records a mapping that is not one of
            :data:`~mimic_bench.design.MAPPINGS` as an ``int``, naming ``mapping``.
    """
    directory = Path(store) / DESIGNS
    json_path = directory / f"{set_name}.json"
    if not json_path.is_file():
        return 1 if (directory / f"{set_name}.csv").is_file() else None
    try:
        record = json.loads(json_path.read_text())
    except (OSError, UnicodeDecodeError, ValueError):
        return 1
    if not isinstance(record, dict) or "mapping" not in record:
        return 1
    mapping = record["mapping"]
    if isinstance(mapping, bool) or not isinstance(mapping, int) or mapping not in MAPPINGS:
        raise SobolDesignError(
            f"{json_path}: mapping {mapping!r} is not one of the design mappings {list(MAPPINGS)}"
        )
    return mapping


def _provenance_problem(json_path: Path) -> str:
    """For a refusal of a stored spec set: when its ``<set>.json`` is absent or unreadable, the
    clause saying so (the set was then read as design mapping 1), else ``""``."""
    try:
        record = json.loads(json_path.read_text())
    except FileNotFoundError:
        state = "absent"
    except (OSError, UnicodeDecodeError, ValueError):
        state = "unreadable"
    else:
        if isinstance(record, dict):
            return ""
        state = "unreadable"
    return (
        f"; its provenance {json_path.name} is {state}, so the set was read as design mapping 1, "
        "and a set stored under another mapping differs"
    )


def _mappings(stored: int, new: int) -> str:
    """The clause naming two designs' mappings when they differ, else ``""``."""
    if stored == new:
        return ""
    return f" (stored set: design mapping {stored}; new set: design mapping {new})"


def check_set_name(spec: CalibrationSpec, set_name: str) -> None:
    """Refuse a design set name that does not match :data:`SET_NAME_PATTERN` in full.

    Raises:
        SobolDesignError: Naming the spec, the name and the pattern.
    """
    if not isinstance(set_name, str) or SET_NAME_PATTERN.fullmatch(set_name) is None:
        raise SobolDesignError(
            f"{spec.source}: design set name {set_name!r} cannot name a file in "
            f"{spec.store / DESIGNS}: it must be one path component matching "
            f"{SET_NAME_PATTERN.pattern} (an ASCII letter or digit, then at most 63 ASCII "
            "letters, digits, '.', '_' or '-')"
        )


PROPOSED = "proposed"
"""The ``kind`` a proposed design set's ``<set>.json`` records."""


class SpecSetNotStoredError(SobolDesignError):
    """A spec set whose design the store does not hold, or holds different from the one the spec
    builds (:func:`stored_design`); a reader may report it as its own refusal."""


def _refuse_case_variant(store: Path, set_name: str) -> None:
    """Refuse a set name that differs only in case from a set stored in ``store``: a
    case-insensitive filesystem (macOS's default) would give both one file."""
    directory = Path(store) / DESIGNS
    if not directory.is_dir():
        return
    for path in sorted(directory.iterdir()):
        if (
            path.suffix in (".csv", ".json")
            and path.stem != set_name
            and path.stem.casefold() == set_name.casefold()
        ):
            raise SobolDesignError(
                f"{path}: design set name {set_name!r} differs only in case from the stored "
                f"set {path.stem!r}; a case-insensitive filesystem would give both one file, "
                "so it is refused"
            )


def _keep_zero_bytes(design: SobolDesign) -> bytes:
    """The design's CSV bytes with every ``keep`` 0: the form a proposed set's SHA-256 covers."""
    return sobol_design_text(with_keep(design, 0)).encode("utf-8")


def _check_proposed_rows(spec: CalibrationSpec, design: SobolDesign, where: str) -> None:
    """Refuse a proposed design the current spec does not map to, bit for bit.

    The columns must be :func:`~mimic_bench.design.sobol_columns`'s, the rows at least one, the
    row ids ``<set>-NNNN`` in order, every unit coordinate in [0, 1], and every row's cells equal,
    written as the CSV writes them (so bit for bit), to those
    :func:`~mimic_bench.design.proposed_cells` computes under the spec and the design's own mapping
    from the row's searched ``u_*`` columns, its ``u_SubSteps_drawn`` and its inert unit
    coordinate.

    Raises:
        SobolDesignError: Naming ``where``, the row and the first column that differs.
    """
    columns = sobol_columns(spec)
    if list(design.columns) != columns:
        raise SobolDesignError(
            f"{where}: columns {list(design.columns)} are not the ones the spec's design has "
            f"{columns}"
        )
    if not design.rows:
        raise SobolDesignError(f"{where}: the proposed set has no rows")
    drawn = spec.substeps is not None and spec.substeps.range is not None
    unit_columns = [f"u_{parameter.name}" for parameter in spec.parameters.searched]
    unit_columns += [SUBSTEPS_DRAWN_COLUMN] if drawn else []
    inert_column = f"u_{spec.inert_control.name}"
    for number, row in enumerate(design.rows):
        expected_id = f"{design.set_name}-{number:04d}"
        if row.row_id != expected_id:
            raise SobolDesignError(
                f"{where}: row {number} has id {row.row_id!r}, not {expected_id!r}"
            )
        units = [float(row.value(column)) for column in unit_columns]
        inert_unit = float(row.value(inert_column))
        for column, unit in zip([*unit_columns, inert_column], [*units, inert_unit], strict=True):
            if not 0.0 <= unit <= 1.0:
                raise SobolDesignError(
                    f"{where}: row {row.row_id}: {column} {unit!r} is outside the unit cube [0, 1]"
                )
        expected = proposed_cells(spec, units, inert_unit, design.mapping)
        for (column, value), (_, wanted) in zip(row.cells, expected, strict=True):
            if cell_text(value) != cell_text(wanted):
                raise SobolDesignError(
                    f"{where}: row {row.row_id}: {column} is {value!r}, but the spec maps the "
                    f"row's unit coordinates to {wanted!r} (a spec whose ranges or scales changed "
                    "since the set was stored, or an edited set), so it is refused"
                )


def _refuse_non_string_keys(document: Any, where: str) -> None:
    """Refuse a mapping key that is not a string, at any depth of ``document``: ``json.dumps``
    would write an integer, float, bool or ``None`` key silently as a string.

    Raises:
        SobolDesignError: Naming ``where`` and the key.
    """
    if isinstance(document, Mapping):
        for key, value in document.items():
            if not isinstance(key, str):
                raise SobolDesignError(
                    f"{where}: key {key!r} is not a string; canonical JSON needs string keys"
                )
            _refuse_non_string_keys(value, f"{where}[{key!r}]")
    elif isinstance(document, (list, tuple)):
        for index, value in enumerate(document):
            _refuse_non_string_keys(value, f"{where}[{index}]")


def _proposed_record(
    spec: CalibrationSpec, design: SobolDesign, provenance: Mapping[str, Any]
) -> dict[str, Any]:
    """A proposed set's ``<set>.json``: kind, set, size, the keep-0 CSV's SHA-256, the spec's
    source and design seed, the caller's provenance (canonical JSON), the numpy and scipy
    versions, and the design's mapping when it is not 1.

    Raises:
        SobolDesignError: If ``provenance`` is not a mapping that canonical JSON can write (string
            keys at every depth, no NaN or infinity, only JSON types).
    """
    if not isinstance(provenance, Mapping):
        raise SobolDesignError(
            f"proposed set {design.set_name!r}: provenance must be a mapping, found "
            f"{type(provenance).__name__}"
        )
    _refuse_non_string_keys(provenance, f"proposed set {design.set_name!r}: provenance")
    try:
        canonical = json.loads(_canonical(dict(provenance)))
    except (TypeError, ValueError) as exc:
        raise SobolDesignError(
            f"proposed set {design.set_name!r}: provenance cannot be written as canonical JSON "
            f"({exc})"
        ) from exc
    record = {
        "kind": PROPOSED,
        "set": design.set_name,
        "size": len(design.rows),
        "csv_sha256": sha256_bytes(_keep_zero_bytes(design)),
        "spec": str(spec.source),
        "design_seed": spec.design.seed,
        "provenance": canonical,
        "numpy": np.__version__,
        "scipy": scipy.__version__,
    }
    if design.mapping != 1:
        record["mapping"] = design.mapping
    return record


def stored_design(spec: CalibrationSpec, store: Path, set_name: str) -> SobolDesign:
    """Resolve a stored design set: the one reader of ``<store>/designs/<set>.csv``.

    A spec set is rebuilt (:func:`~mimic_bench.design.sobol_design`) under its recorded mapping
    (:func:`recorded_mapping`) and its stored CSV must equal it in every column but ``keep``. Any
    other name must be a stored proposed set: its ``<set>.json`` says ``kind: proposed``; its CSV
    is in the form the store writes, and with every ``keep`` 0 has the recorded SHA-256 (so
    ``run --keep`` may change ``keep`` and nothing else); and the current spec maps every row's
    unit coordinates to its stored values bit for bit (:func:`_check_proposed_rows`, under the
    set's recorded mapping), so a spec whose ranges or scales changed after the set was stored is
    refused, as a changed spec set is. Read only; the caller holds the store lock.

    Args:
        spec: The loaded calibration spec.
        store: The run store (normally ``spec.store``).
        set_name: A spec set's or a stored proposed set's name.

    Returns:
        The stored design, with its stored ``keep`` marks and its recorded mapping.

    Raises:
        SpecSetNotStoredError: If a spec set's design is not stored or differs from the rebuilt
            one.
        SobolDesignError: If the name does not match :data:`SET_NAME_PATTERN`, a spec set's CSV
            cannot be parsed or its columns collide, the set records an unknown mapping, or the
            name is neither a spec set nor a stored proposed set that passes every check above;
            the message names the reason.
    """
    check_set_name(spec, set_name)
    directory = Path(store) / DESIGNS
    csv_path = directory / f"{set_name}.csv"
    json_path = directory / f"{set_name}.json"
    names = list(spec_set_names(spec))
    if set_name in names:
        rebuilt = sobol_design(spec, set_name, recorded_mapping(store, set_name))
        if not csv_path.is_file():
            raise SpecSetNotStoredError(
                f"{csv_path}: the store holds no design for set {set_name!r} (run `run --set "
                f"{set_name}` first)"
            )
        stored = parse_sobol_design(csv_path, rebuilt.mapping)
        if not same_design(stored, rebuilt):
            raise SpecSetNotStoredError(
                f"{csv_path}: the stored design differs from the one the spec builds for set "
                f"{set_name!r}; its runs are not this spec's{_provenance_problem(json_path)}"
            )
        return stored
    if not json_path.is_file():
        raise SobolDesignError(
            f"{spec.source}: design set {set_name!r} is not one of the spec's sets {names}, and "
            f"the store {store} holds no proposed set of that name ({json_path} is absent)"
        )
    _refuse_case_variant(store, set_name)
    try:
        record = json.loads(json_path.read_text())
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise SobolDesignError(f"{json_path}: unreadable design provenance ({exc})") from exc
    if not isinstance(record, dict) or record.get("kind") != PROPOSED:
        found = record.get("kind") if isinstance(record, dict) else None
        raise SobolDesignError(
            f"{json_path}: set {set_name!r} is not one of the spec's sets {names}, and its "
            f"provenance does not say kind: {PROPOSED} (found {found!r}), so it is refused"
        )
    if not csv_path.is_file():
        raise SobolDesignError(f"{csv_path}: the proposed set {set_name!r} has no stored CSV")
    stored = parse_sobol_design(csv_path, recorded_mapping(store, set_name))
    if csv_path.read_bytes() != sobol_design_text(stored).encode("utf-8"):
        raise SobolDesignError(
            f"{csv_path}: the proposed set's CSV is not in the form the store writes (an edited "
            "file), so it is refused"
        )
    digest = sha256_bytes(_keep_zero_bytes(stored))
    if digest != record.get("csv_sha256"):
        raise SobolDesignError(
            f"{csv_path}: SHA-256 {digest} (every keep 0) differs from the recorded "
            f"{record.get('csv_sha256')!r} in {json_path.name}; the set was changed after it was "
            "stored, so it is refused"
        )
    _check_proposed_rows(spec, stored, str(csv_path))
    return stored


def check_proposed_name(spec: CalibrationSpec, set_name: str) -> None:
    """Refuse a name a proposed set cannot be stored under, writing nothing: one outside
    :data:`SET_NAME_PATTERN` (:func:`check_set_name`), a spec set's name or one differing from a
    spec set's only in case (:func:`~mimic_bench.design.refuse_spec_set_name`), or one differing
    only in case from a set stored in the spec's store (a case-insensitive filesystem would give
    both one file). The name refusals of :func:`check_proposed_set`, for a caller that has no
    design yet (a wave's names, checked before its region is computed).

    Raises:
        SobolDesignError: Naming the rule.
    """
    check_set_name(spec, set_name)
    refuse_spec_set_name(spec, set_name)
    _refuse_case_variant(spec.store, set_name)


@dataclass(frozen=True)
class ProposedSetCheck:
    """What :func:`check_proposed_set` found for a proposed set it accepts.

    Attributes:
        record: The ``<set>.json`` the set is stored with (:func:`_proposed_record`).
        stored: The set already stored under the name with its JSON, equal to the new one but for
            ``keep`` (nothing is to be written), or None.
        left: A CSV left without its JSON (an interrupted store), in the form the store writes and
            equal to the new set but for ``keep`` (only the JSON is to be written), or None.
    """

    record: dict[str, Any]
    stored: SobolDesign | None
    left: SobolDesign | None


def check_proposed_set(
    spec: CalibrationSpec,
    set_name: str,
    design: SobolDesign,
    provenance: Mapping[str, Any],
) -> ProposedSetCheck:
    """Every refusal :func:`store_proposed_design` applies to a proposed set, writing nothing (the
    caller holds the store lock): the name (:func:`check_proposed_name`, and the design's own
    name), the rows (:func:`_check_proposed_rows`: the ones the spec maps their unit coordinates
    to, bit for bit), the provenance (:func:`_proposed_record`: a mapping canonical JSON can
    write), and a set already stored under the name: accepted only when its CSV equals the new
    one but for ``keep``; a CSV left without its JSON (read as mapping 1) only when it is also in
    the form the store writes and the new set is mapping 1 too; a JSON left without its CSV only
    when it records the new set's kind, mapping and keep-0 SHA-256 (the CSV is then to be
    written). The one home of these rules: the store and a wave's
    check before either of its sets is stored (:func:`mimic_bench.region.check_storable`) both call
    it.

    Returns:
        The record to write, and the set already stored or the CSV left without its JSON.

    Raises:
        SobolDesignError: Naming the rule that refuses the set or its provenance.
    """
    check_proposed_name(spec, set_name)
    if design.set_name != set_name:
        raise SobolDesignError(
            f"proposed design {design.set_name!r} cannot be stored as set {set_name!r}"
        )
    _check_proposed_rows(spec, design, f"proposed set {set_name!r}")
    record = _proposed_record(spec, design, provenance)
    directory = spec.store / DESIGNS
    csv_path = directory / f"{set_name}.csv"
    json_path = directory / f"{set_name}.json"
    new = _keep_zero_bytes(design)
    if json_path.exists() and not csv_path.exists():
        mapping = recorded_mapping(spec.store, set_name)
        try:
            left_record = json.loads(json_path.read_text())
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            raise SobolDesignError(f"{json_path}: unreadable design provenance ({exc})") from exc
        found = left_record if isinstance(left_record, dict) else {}
        differing = [
            field
            for field, wanted in (("kind", PROPOSED), ("csv_sha256", record["csv_sha256"]))
            if found.get(field) != wanted
        ] + (["mapping"] if mapping != design.mapping else [])
        if differing:
            raise SobolDesignError(
                f"{json_path}: is left without its CSV and records another proposed set "
                f"({', '.join(differing)} differ{_mappings(mapping, design.mapping)}); a "
                "proposed set is never overwritten, so it is refused"
            )
        return ProposedSetCheck(left_record, None, None)
    if json_path.exists():
        existing = stored_design(spec, spec.store, set_name)
        if _keep_zero_bytes(existing) != new:
            raise SobolDesignError(
                f"{csv_path}: a different proposed set is already stored as {set_name!r}"
                f"{_mappings(existing.mapping, design.mapping)}; a proposed set is never "
                "overwritten, so give the new one another name"
            )
        return ProposedSetCheck(record, existing, None)
    if csv_path.exists():
        left = parse_sobol_design(csv_path)  # a CSV without its JSON is mapping 1
        if design.mapping != left.mapping:
            raise SobolDesignError(
                f"{csv_path}: is left without its provenance {json_path.name}, so it is a design "
                f"mapping 1 set{_mappings(left.mapping, design.mapping)}; it is not relabelled, "
                "so it is refused"
            )
        if csv_path.read_bytes() != sobol_design_text(left).encode("utf-8"):
            raise SobolDesignError(
                f"{csv_path}: is left without its provenance {json_path.name} and is not in the "
                "form the store writes (an edited file), so it is refused"
            )
        if _keep_zero_bytes(left) != new:
            raise SobolDesignError(
                f"{csv_path}: holds another design without its provenance {json_path.name}; a "
                "proposed set is never overwritten, so it is refused"
            )
        return ProposedSetCheck(record, None, left)
    return ProposedSetCheck(record, None, None)


def store_proposed_design(
    spec: CalibrationSpec,
    set_name: str,
    design: SobolDesign,
    provenance: Mapping[str, Any],
    report: Callable[[str], None],
) -> SobolDesign:
    """Store a proposed design set in ``<store>/designs/`` (the caller holds the store lock).

    Writes ``<set>.json`` (:func:`_proposed_record`: ``kind: proposed``, the SHA-256 of the CSV
    with every ``keep`` 0, the spec's source and design seed, ``provenance`` as canonical JSON (the
    caller records there the file and SHA-256 the points were drawn from, the seed given to
    :func:`~mimic_bench.design.proposed_design` and the settings), the numpy and scipy versions,
    and the design's mapping when it is not 1), then ``<set>.csv``
    (:func:`~mimic_bench.design.sobol_design_text`'s bytes). Every refusal is
    :func:`check_proposed_set`'s, made before anything is written: the design must be the one the
    spec maps its unit coordinates to (:func:`_check_proposed_rows`); a set already stored under
    the name is accepted only when its CSV bytes equal the new ones but for ``keep``, and nothing
    is written; otherwise it is refused: a proposed set is never overwritten.
    A CSV left without its JSON (an interrupted store before mappings were versioned, read as
    mapping 1) is completed only when it is in the form the store writes, the new set is mapping 1
    and equals it but for ``keep``; a JSON left without its CSV only when it records the new set's
    kind, mapping and keep-0 SHA-256; otherwise it is refused and nothing is written. The store's
    manifest is the caller's to write.

    Args:
        spec: The loaded calibration spec, whose ``store`` receives the set.
        set_name: The set's name: :data:`SET_NAME_PATTERN`, not a spec set's, not differing only
            in case from a spec set's or a stored set's, and the design's own.
        design: The proposed design (:func:`~mimic_bench.design.proposed_design`).
        provenance: Where the points came from, as a JSON-writable mapping.
        report: Where the line saying what was done goes.

    Returns:
        The stored design (the one already stored, with its ``keep`` marks, when it was).

    Raises:
        SobolDesignError: If any rule above refuses the set or its provenance.
    """
    checked = check_proposed_set(spec, set_name, design, provenance)
    if checked.stored is not None:
        report(f"design {set_name}: the proposed set is already stored, unchanged")
        return checked.stored
    directory = spec.store / DESIGNS
    csv_path, json_path = directory / f"{set_name}.csv", directory / f"{set_name}.json"
    if not json_path.exists():  # the JSON first: a CSV alone would read as mapping 1
        _write_json(json_path, checked.record)
    if checked.left is not None:
        design = checked.left
    else:
        write_atomic(csv_path, sobol_design_text(design).encode("utf-8"))
    report(
        f"design {set_name}: stored proposed set, {len(design.rows)} rows, CSV SHA-256 "
        f"{checked.record['csv_sha256'][:12]}"
    )
    return design


def store_proposed_set(
    spec: CalibrationSpec,
    set_name: str,
    design: SobolDesign,
    provenance: Mapping[str, Any],
    report: Callable[[str], None],
) -> SobolDesign:
    """Take the store lock, store a proposed set (:func:`store_proposed_design`, every rule and
    refusal its own), update the store's manifest, and release the lock.

    For a caller that does not hold the lock (``confirm``, which then runs the set through
    :func:`run_round`, taking the lock again). The store directory is created when absent.

    Raises:
        StoreLockedError: If the store is locked.
        SobolDesignError: As :func:`store_proposed_design`.
    """
    spec.store.mkdir(parents=True, exist_ok=True)
    with StoreLock(spec.store):
        manifest = StoreManifest(spec.store)
        try:
            stored = store_proposed_design(spec, set_name, design, provenance, report)
        except BaseException:  # its files may be written: listed, as the run bodies list theirs
            manifest.update_after_error(report)
            raise
        manifest.update(designs=True, report=report)
    return stored


DESIGN_IDENTITY_SKIPS = ("scipy", "numpy", "rebuilt_with")
"""The fields of a spec set's ``<set>.json`` that do not identify its design (the libraries that
built and rebuilt it)."""


def _refuse_other_pending_provenance(json_path: Path, provenance: Mapping[str, Any]) -> None:
    """Refuse a spec set's ``<set>.json`` left without its CSV (an interrupted store) that does not
    describe the design being stored: every field but :data:`DESIGN_IDENTITY_SKIPS` (set, seed,
    design seed, set index, size and mapping) must be the new provenance's.

    Raises:
        SobolDesignError: Naming the file and the fields that differ, or an unreadable file.
    """
    try:
        recorded = json.loads(json_path.read_text())
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise SobolDesignError(f"{json_path}: unreadable design provenance ({exc})") from exc
    found = recorded if isinstance(recorded, dict) else {}
    fields = (set(found) | set(provenance)) - set(DESIGN_IDENTITY_SKIPS)
    differing = sorted(field for field in fields if found.get(field) != provenance.get(field))
    if differing:
        raise SobolDesignError(
            f"{json_path}: is left without its CSV and describes another design ({differing} "
            "differ from the one the spec builds now), so it is refused and nothing is written"
        )


def store_design(
    spec: CalibrationSpec, set_name: str, keep: int | None, report: Callable[[str], None]
) -> SobolDesign:
    """Build a set's design and bring ``<store>/designs/<set>.csv`` and ``.json`` up to date.

    A spec set is rebuilt under its recorded mapping (:func:`recorded_mapping`; a set not yet
    stored takes :data:`~mimic_bench.design.MAPPING_VERSION`). A stored design must equal the
    rebuilt one exactly in every column but ``keep``; then ``keep`` is the stored one, or, with
    ``keep`` given, 1 on the first ``keep`` rows only, and the CSV is rewritten when that changes
    it. The provenance file records the seed, set index, size, the scipy and numpy versions that
    built the stored design and its mapping when it is not 1, and is written before a new CSV; a
    JSON left without its CSV is completed only when it describes the design being stored
    (:func:`_refuse_other_pending_provenance`). A later command run with other versions, whose
    rebuilt design is still equal, is recorded in it and not refused.

    A name that is not one of the spec's sets must be a stored proposed set, which is resolved
    (:func:`stored_design`) rather than rebuilt; with ``keep`` given only its ``keep`` column is
    rewritten, and its ``.json`` is left as stored.

    Raises:
        SobolDesignError: If the set's name does not match :data:`SET_NAME_PATTERN`
            (:func:`check_set_name`), differs only in case from a stored set's (a
            case-insensitive filesystem, such as macOS's default, would give both one file), the
            set is unknown, the stored design differs from the rebuilt one, or a proposed set is
            refused by :func:`stored_design`, or the set records an unknown mapping.
    """
    check_set_name(spec, set_name)
    directory = spec.store / DESIGNS
    csv_path = directory / f"{set_name}.csv"
    if set_name not in spec_set_names(spec):
        _refuse_case_variant(spec.store, set_name)
        design = stored_design(spec, spec.store, set_name)
        if keep is not None:
            design = with_keep(design, keep)
        text = sobol_design_text(design).encode("utf-8")
        if csv_path.read_bytes() != text:
            _write_atomic(csv_path, text)
        return design
    rebuilt = sobol_design(spec, set_name, recorded_mapping(spec.store, set_name))
    _refuse_case_variant(spec.store, set_name)
    json_path = directory / f"{set_name}.json"
    design = rebuilt
    if csv_path.exists():
        stored = parse_sobol_design(csv_path, rebuilt.mapping)
        if not same_design(stored, rebuilt):
            raise SobolDesignError(
                f"{csv_path}: the stored design differs from the one the spec builds for set "
                f"{set_name!r}; the store holds runs of another design (a changed spec, seed or "
                f"library), so it is refused{_provenance_problem(json_path)}"
            )
        design = stored
    if keep is not None:
        design = with_keep(design, keep)
    provenance = design_provenance(spec, set_name, rebuilt.mapping)
    existed = json_path.exists()
    if existed and not csv_path.exists():  # a JSON left alone: only for the design it describes
        _refuse_other_pending_provenance(json_path, provenance)
    if not existed:  # the JSON first: a CSV alone would read as mapping 1
        _write_json(json_path, provenance)
    text = sobol_design_text(design).encode("utf-8")
    if not csv_path.exists() or csv_path.read_bytes() != text:
        _write_atomic(csv_path, text)
    if existed:
        try:
            recorded = json.loads(json_path.read_text())
        except (OSError, ValueError) as exc:
            raise SobolDesignError(f"{json_path}: unreadable design provenance ({exc})") from exc
        current = {"scipy": provenance["scipy"], "numpy": provenance["numpy"]}
        built = {"scipy": recorded.get("scipy"), "numpy": recorded.get("numpy")}
        if current != built:
            later = recorded.setdefault("rebuilt_with", [])
            if not any({k: e.get(k) for k in current} == current for e in later):
                later.append({**current, "utc": store_files._utc_now()})
                _write_json(json_path, recorded)
            report(
                f"design {set_name}: rebuilt with scipy {current['scipy']}, numpy "
                f"{current['numpy']} (built with scipy {built['scipy']}, numpy {built['numpy']}); "
                "the rebuilt design is equal, recorded"
            )
    return design
