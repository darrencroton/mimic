"""Provenance: the SHA-256 the bench records of the bytes it reads.

A recorded digest is taken from the bytes read, so it names those bytes and not a file that may have
changed since.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

HASH_CHUNK_BYTES = 1 << 20
"""The read size when a file is hashed in chunks."""


def sha256_bytes(data: bytes) -> str:
    """The SHA-256 of bytes, as hex."""
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    """The SHA-256 of a file, as hex, read in :data:`HASH_CHUNK_BYTES` chunks.

    Raises:
        OSError: If the file cannot be read.
    """
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(HASH_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()
