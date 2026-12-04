"""The SHA-256 manifest format, and its writer, parser and checker.

A manifest is a file named :data:`MANIFEST` in the format ``shasum -a 256 -c`` reads from inside
its own directory: ``<sha256>  <relative path>`` per line, sorted by path. The run store writes its
manifest in this format (:class:`mimic_bench.store.StoreManifest`); :func:`write_manifest` writes
one over given files, :func:`parse_manifest` reads one, and :func:`check_manifest` checks every
file one lists against its entry.

Usage:
    write_manifest(directory, ["a.json", "runs/b.csv"])
    files = check_manifest(directory, ("a.json",))
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable, Sequence

from mimic_bench.provenance import sha256_bytes

MANIFEST = "manifest.sha256"

_DIGEST = re.compile(r"[0-9a-f]{64}")


class ManifestError(ValueError):
    """A manifest, or a file it lists, that cannot be used; the message names the file."""


def write_manifest(directory: Path, relatives: Iterable[str]) -> Path:
    """Write ``<directory>/manifest.sha256`` over the given files, sorted by path.

    Args:
        directory: The directory the paths are relative to.
        relatives: POSIX paths relative to ``directory``.

    Returns:
        The manifest's path.
    """
    directory = Path(directory)
    lines = [
        f"{sha256_bytes((directory / relative).read_bytes())}  {relative}\n"
        for relative in sorted(relatives)
    ]
    manifest = directory / MANIFEST
    manifest.write_text("".join(lines))
    return manifest


def parse_manifest(data: bytes, path: Path) -> dict[str, str]:
    """Parse a manifest into ``{relative path: sha256}``.

    Raises:
        ManifestError: If a line is not ``<64 hex digits>  <path>``, or a path repeats.
    """
    entries: dict[str, str] = {}
    for number, line in enumerate(data.decode("utf-8", errors="replace").splitlines(), start=1):
        digest, separator, relative = line.partition("  ")
        if not separator or not _DIGEST.fullmatch(digest) or not relative:
            raise ManifestError(f"{path}:{number}: malformed manifest line {line!r}")
        if relative in entries:
            raise ManifestError(f"{path}:{number}: {relative} is listed twice")
        entries[relative] = digest
    return entries


def check_manifest(directory: Path, required: Sequence[str]) -> dict[str, bytes]:
    """Check a directory's manifest; return its bytes and those of every file it lists.

    Each listed file is read once and its SHA-256 taken from the bytes returned, so a caller
    parses exactly what was checked. A file the manifest does not list is not read; a listed
    manifest of a subdirectory, which binds that subdirectory's files, is checked like any other
    listed file.

    Args:
        directory: The directory holding the manifest.
        required: Files the caller reads, each of which must be listed.

    Returns:
        ``{relative path: bytes}`` for the manifest (:data:`MANIFEST`) and every listed file.

    Raises:
        ManifestError: If the manifest is missing or malformed, a required file is not listed,
            or a listed file is missing or differs from its entry.
    """
    directory = Path(directory)
    path = directory / MANIFEST
    try:
        manifest = path.read_bytes()
    except OSError as exc:
        raise ManifestError(f"{path}: cannot read the manifest ({exc.strerror})") from exc
    entries = parse_manifest(manifest, path)
    missing = [name for name in required if name not in entries]
    if missing:
        raise ManifestError(f"{path}: has no entry for {', '.join(missing)}")
    files = {MANIFEST: manifest}
    for relative, digest in entries.items():
        target = directory / relative
        try:
            files[relative] = target.read_bytes()
        except OSError as exc:
            raise ManifestError(
                f"{target}: listed in {MANIFEST} and unreadable ({exc.strerror})"
            ) from exc
        if sha256_bytes(files[relative]) != digest:
            raise ManifestError(f"{target}: SHA-256 differs from its {MANIFEST} entry")
    return files
