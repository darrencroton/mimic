#!/usr/bin/env python3
"""The length of per-snapshot galaxy properties, resolved when code is generated.

A galaxy property of type ``float_per_snapshot`` or ``double_per_snapshot`` holds
one value per snapshot of the simulation package the build serves, inline in the
galaxy record. Its length is the number of entries in that package's snapshot
list, ``input.snapshot_list_file`` in ``simulations/<sim>/simulation_info.yaml``,
counted as ``read_snap_list()`` in ``src/core/init.c`` counts them: leading
whitespace is skipped, and a blank line or one whose first other character is
``#`` is not an entry.

This module holds that rule once for the two scripts that need it:
``generate_properties.py``, which emits the length as
``MIMIC_SNAPSHOT_ARRAY_LENGTH``, and ``check_generated.py``, which checks the
generated files against the same source hash. When a build declares a
per-snapshot property, the resolved length, the snapshot list's path and this
file's own path and bytes join that hash, so an edited list or an edited rule
regenerates the code; when it declares none, the hash is left as it was.

It reads only the ``type`` strings of the galaxy property files it is handed and
imports nothing from the generator.
"""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

import yaml
from discovery import REPO_ROOT, rel

#: The property types that declare one value per snapshot, by base C type.
PER_SNAPSHOT_TYPES = ("float_per_snapshot", "double_per_snapshot")

#: The header that defines ABSOLUTEMAXSNAPS, the most entries a snapshot list may hold.
CONSTANTS_HEADER = REPO_ROOT / "src" / "include" / "constants.h"

_HELPER_PATH = Path(__file__).resolve()
_MAX_SNAPS_DEFINE = re.compile(rb"^\s*#\s*define\s+ABSOLUTEMAXSNAPS\s+(\d+)\b", re.MULTILINE)
# The characters C's isspace() skips in the default locale.
_C_WHITESPACE = b" \t\n\v\f\r"


@dataclass(frozen=True)
class SnapshotArrayLength:
    """The resolved length of a build's per-snapshot properties.

    Attributes:
        length: Entries in the simulation package's snapshot list (1 to ABSOLUTEMAXSNAPS).
        snapshot_list: The list the length was counted from.
    """

    length: int
    snapshot_list: Path


def display_path(path: Path) -> str:
    """Return a path relative to the repository when it lies inside it, else as given."""
    try:
        return rel(path)
    except ValueError:
        return str(path)


def declares_per_snapshot_property(galaxy_property_files: Iterable[Path]) -> bool:
    """Return whether any galaxy property in the given files has a per-snapshot type.

    Each file is read on its own, as the ``galaxy_properties`` list of a property
    YAML file; nothing is merged or validated beyond what deciding needs.
    """
    for path in galaxy_property_files:
        try:
            data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError) as exc:
            raise ValueError(
                f"{display_path(Path(path))}: cannot read property metadata: {exc}"
            ) from exc
        if not isinstance(data, dict):
            raise ValueError(f"{display_path(Path(path))}: expected a YAML mapping")
        for prop in data.get("galaxy_properties") or []:
            if isinstance(prop, dict) and prop.get("type") in PER_SNAPSHOT_TYPES:
                return True
    return False


def absolute_max_snaps(constants_header: Path = CONSTANTS_HEADER) -> int:
    """Return ABSOLUTEMAXSNAPS as ``src/include/constants.h`` defines it."""
    try:
        match = _MAX_SNAPS_DEFINE.search(constants_header.read_bytes())
    except OSError as exc:
        raise ValueError(f"{display_path(constants_header)}: cannot read: {exc}") from exc
    if match is None:
        raise ValueError(f"{display_path(constants_header)}: no '#define ABSOLUTEMAXSNAPS <n>'")
    return int(match.group(1))


def count_snapshot_entries(snapshot_list: Path) -> int:
    """Return the number of entries ``read_snap_list()`` counts in a snapshot list."""
    try:
        lines = snapshot_list.read_bytes().splitlines()
    except OSError as exc:
        raise ValueError(
            f"Snapshot list '{display_path(snapshot_list)}' cannot be read: {exc}"
        ) from exc
    count = 0
    for line in lines:
        stripped = line.lstrip(_C_WHITESPACE)
        if stripped and not stripped.startswith(b"#"):
            count += 1
    return count


def snapshot_list_path(simulation_root: Path) -> Path:
    """Return the snapshot list a simulation package declares in its ``simulation_info.yaml``.

    The declared path is relative to the repository root, as the run-time reader
    opens it from there.
    """
    info_path = simulation_root / "simulation_info.yaml"
    try:
        info = yaml.safe_load(info_path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise ValueError(f"{display_path(info_path)}: cannot read: {exc}") from exc
    declared = (
        (info.get("input") or {}).get("snapshot_list_file") if isinstance(info, dict) else None
    )
    if not isinstance(declared, str) or not declared:
        raise ValueError(f"{display_path(info_path)}: no input.snapshot_list_file")
    path = Path(declared)
    return path if path.is_absolute() else REPO_ROOT / path


def resolve_snapshot_array_length(
    simulation_root: Path, constants_header: Path = CONSTANTS_HEADER
) -> SnapshotArrayLength:
    """Return the per-snapshot length of a simulation package, refusing an unusable list.

    The list must exist and hold between 1 and ABSOLUTEMAXSNAPS entries, the
    bounds ``read_snap_list()`` enforces at run time.
    """
    path = snapshot_list_path(simulation_root)
    if not path.is_file():
        raise ValueError(
            f"Snapshot list '{display_path(path)}' (input.snapshot_list_file of "
            f"{display_path(simulation_root / 'simulation_info.yaml')}) does not exist"
        )
    count = count_snapshot_entries(path)
    max_snaps = absolute_max_snaps(constants_header)
    if count == 0:
        raise ValueError(f"Snapshot list '{display_path(path)}' has no entries")
    if count > max_snaps:
        raise ValueError(
            f"Snapshot list '{display_path(path)}' has {count} entries, more than "
            f"ABSOLUTEMAXSNAPS ({max_snaps})"
        )
    return SnapshotArrayLength(length=count, snapshot_list=path)


def resolve_for_build(
    galaxy_property_files: Iterable[Path], simulation_root: Path
) -> Optional[SnapshotArrayLength]:
    """Return the build's per-snapshot length, or None when it declares no such property."""
    if not declares_per_snapshot_property(galaxy_property_files):
        return None
    return resolve_snapshot_array_length(simulation_root)


def update_source_hash(md5, resolved: Optional[SnapshotArrayLength]) -> None:
    """Add the per-snapshot terms to a source hash; add nothing when ``resolved`` is None.

    The terms are this file's path and bytes, the snapshot list's path and the
    resolved length.
    """
    if resolved is None:
        return
    md5.update(display_path(_HELPER_PATH).encode("utf-8"))
    md5.update(_HELPER_PATH.read_bytes())
    md5.update(display_path(resolved.snapshot_list).encode("utf-8"))
    md5.update(f"MIMIC_SNAPSHOT_ARRAY_LENGTH={resolved.length}".encode("utf-8"))
