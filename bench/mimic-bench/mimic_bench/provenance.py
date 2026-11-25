"""Provenance: the SHA-256 the bench records of the bytes it reads.

The run store (a run key, ``inputs_sha256``, the manifest), the reduction, training, the region,
the posterior, the benchmark, the rescore and the report hash what they record with
:func:`sha256_bytes`, taken from the bytes they read, so a recorded digest names those bytes and
not a file that may have changed since.

Usage:
    digest = sha256_bytes(path.read_bytes())
"""

from __future__ import annotations

import hashlib


def sha256_bytes(data: bytes) -> str:
    """Return the SHA-256 of bytes, as hex."""
    return hashlib.sha256(data).hexdigest()
