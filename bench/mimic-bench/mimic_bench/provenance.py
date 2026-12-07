"""Provenance: the SHA-256 the bench records of the bytes it reads.

A recorded digest is taken from the bytes read, so it names those bytes and not a file that may have
changed since.
"""

from __future__ import annotations

import hashlib


def sha256_bytes(data: bytes) -> str:
    """The SHA-256 of bytes, as hex."""
    return hashlib.sha256(data).hexdigest()
