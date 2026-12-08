"""The environment record: the bench's own state and the libraries of the process that ran it.

:func:`environment` returns a JSON-able mapping recorded beside what the process writes: the run
store adds it to each stored reduction under ``environment``, and
:func:`mimic_bench.multi_emulator.save_emulator` writes it as an emulator directory's
``environment.json``. Its keys are ``bench`` (``name``, ``version``, the ``commit`` of the git
repository the package lives in, and ``local_changes``: whether ``git status`` reports anything
under ``bench/mimic-bench/`` or in one of the helpers in :data:`OUTSIDE_HELPERS`, an untracked file
included), ``libraries`` (the installed version of each of :data:`LIBRARIES`, read without importing
it), ``blas_lapack`` (the BLAS libraries ``threadpoolctl`` finds loaded, and the BLAS and LAPACK
that numpy and scipy were built against) and ``python``. Git runs against the package's own
directory, never the working directory; ``commit`` and ``local_changes`` are ``None`` when git is
unavailable or the package's files are not tracked.

The record is provenance only: nothing reads it back, compares it or refuses on it. A field that
cannot be read is recorded as ``None``, and :func:`environment` never raises.

It is computed once per process, by the first call, and cached under a lock (the run store reduces
in worker threads); every caller gets the same object, which callers must not mutate. So
``local_changes`` describes the package when the process first asked. :func:`_reset_cache` clears
the cache, for tests that must not depend on a warm one.
"""

from __future__ import annotations

import platform
import subprocess
import threading
from importlib import metadata
from pathlib import Path
from typing import Any, Callable

from mimic_bench import __version__

PACKAGE_NAME = "mimic_bench"
"""The package's name, as recorded under ``bench``."""

PACKAGE_DIRECTORY = Path(__file__).resolve().parents[1]
"""``bench/mimic-bench``: the directory git runs in, and whose changes ``local_changes`` reports."""

OUTSIDE_HELPERS = (
    "plot/mimic-plot/hdf5_reader.py",
    "plot/mimic-plot/output_schema.py",
    "observations/mimic_observations.py",
)
"""The helpers outside the package that the reducer set hashes, by path from the repository's top:
an edit to one is a local change too."""

LIBRARIES = (
    "numpy",
    "scipy",
    "h5py",
    "PyYAML",
    "scikit-learn",
    "joblib",
    "threadpoolctl",
    "matplotlib",
)
"""The distributions whose installed versions the record holds."""

GIT_TIMEOUT_S = 30.0
"""Seconds one git command may take before its fields are recorded as ``None``."""

_LOCK = threading.Lock()
_CACHED: dict[str, Any] | None = None


def environment() -> dict[str, Any]:
    """This process's environment record, computed once and shared (see the module docstring); never
    raises."""
    global _CACHED
    with _LOCK:
        if _CACHED is None:
            _CACHED = _compute_environment()
        return _CACHED


def _reset_cache() -> None:
    """Forget the cached record, so the next :func:`environment` call computes a new one."""
    global _CACHED
    with _LOCK:
        _CACHED = None


def _compute_environment() -> dict[str, Any]:
    """Compute a new environment record, without the cache. Never raises."""
    return {
        "bench": _bench(),
        "libraries": _libraries(),
        "blas_lapack": {"loaded": _loaded(), "built_against": _built_against()},
        "python": _python(),
    }


def _guarded(read: Callable[[], Any]) -> Any:
    """``read()``, or ``None`` when it raises: the record never stops a command."""
    try:
        return read()
    except Exception:  # provenance only: an unreadable field is recorded as None
        return None


def _text(value: Any) -> str | None:
    """A recorded value as text (``None`` kept), so the record is always JSON-able."""
    return None if value is None else str(value)


def _git(*arguments: str) -> str:
    """The standard output of one git command run in :data:`PACKAGE_DIRECTORY`.

    Raises:
        Exception: Whatever running git raises (git missing, a non-zero exit, a timeout).
    """
    return subprocess.run(
        ["git", "-C", str(PACKAGE_DIRECTORY), *arguments],
        capture_output=True,
        text=True,
        check=True,
        timeout=GIT_TIMEOUT_S,
    ).stdout


def _bench() -> dict[str, Any]:
    """The package's name, version, git commit and whether it has local changes."""
    identity: dict[str, Any] = {"name": PACKAGE_NAME, "version": __version__}
    try:
        if not _git("ls-files", "--", PACKAGE_NAME).strip():
            return {**identity, "commit": None, "local_changes": None}
        commit = _git("rev-parse", "HEAD").strip()
        # A global option, before the subcommand: recording provenance never rewrites the index.
        status = _git(
            "--no-optional-locks",
            "status",
            "--porcelain",
            "--untracked-files=all",
            "--",
            ".",
            *(f":(top){path}" for path in OUTSIDE_HELPERS),
        )
    except Exception:  # provenance only: git missing or failing records None
        return {**identity, "commit": None, "local_changes": None}
    return {**identity, "commit": commit or None, "local_changes": bool(status.strip())}


def _libraries() -> dict[str, str | None]:
    """The installed version of each of :data:`LIBRARIES`, ``None`` for one not installed."""
    return {name: _guarded(lambda name=name: _text(metadata.version(name))) for name in LIBRARIES}


def _loaded() -> list[dict[str, str | None]] | None:
    """The BLAS libraries threadpoolctl finds loaded, or ``None`` when it cannot be asked."""

    def read() -> list[dict[str, str | None]]:
        import scipy.linalg  # noqa: F401 (loads scipy's LAPACK, so threadpoolctl can see it)
        from threadpoolctl import threadpool_info

        return [
            {key: _text(entry.get(key)) for key in ("internal_api", "version", "filepath")}
            for entry in threadpool_info()
            if entry.get("user_api") == "blas"
        ]

    return _guarded(read)


def _built_against() -> dict[str, dict[str, dict[str, str | None] | None] | None]:
    """Per numpy and scipy, the BLAS and LAPACK they were built against, each ``None`` when its
    build configuration cannot be read."""

    def of(module_name: str) -> dict[str, dict[str, str | None] | None]:
        module = __import__(module_name)
        dependencies = module.show_config(mode="dicts")["Build Dependencies"]

        def dependency(api: str) -> dict[str, str | None]:
            entry = dependencies[api]
            return {"name": _text(entry["name"]), "version": _text(entry["version"])}

        return {api: _guarded(lambda api=api: dependency(api)) for api in ("blas", "lapack")}

    return {name: _guarded(lambda name=name: of(name)) for name in ("numpy", "scipy")}


def _python() -> dict[str, str | None]:
    """The interpreter's version and implementation, and the platform."""
    return {
        "version": _guarded(platform.python_version),
        "implementation": _guarded(platform.python_implementation),
        "platform": _guarded(platform.platform),
    }
