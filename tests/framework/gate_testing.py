"""
Helpers shared by the tests that exercise the identity gates' functions without a build.

Those tests load a gate script by path, call its verdict functions on synthetic inputs, create
throwaway git repositories, and expect refusals to be ``AssertionError`` messages.
"""

from __future__ import annotations

import contextlib
import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from typing import Callable, Iterator
from unittest import mock

import numpy

#: The galaxy record of the synthetic runs the gate tests build, and three of its rows for one
#: snapshot; the last is a created row (UniqueGalaxyID < 0).
GALAXY_DTYPE = numpy.dtype([("UniqueGalaxyID", "<i8"), ("Mvir", "<f4")])
GALAXY_ROWS = [(1, 1.0), (2, 2.0), (-1, 3.0)]

#: Git isolated from the user's and the system's configuration, with a fixed identity.
GIT_ENV = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "Gate Test",
    "GIT_AUTHOR_EMAIL": "gate-test@example.invalid",
    "GIT_COMMITTER_NAME": "Gate Test",
    "GIT_COMMITTER_EMAIL": "gate-test@example.invalid",
}

#: Variables that point git at a repository, which a git hook sets for the real one; cleared so a
#: throwaway repository can never resolve to it.
GIT_UNSET = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")


@contextlib.contextmanager
def isolated_git() -> Iterator[None]:
    """``os.environ`` with ``GIT_ENV`` set and ``GIT_UNSET`` removed; restored on exit."""
    with mock.patch.dict(os.environ, GIT_ENV):
        for name in GIT_UNSET:
            os.environ.pop(name, None)
        yield


def git_output(repo: Path, *args: str) -> str:
    """The stripped standard output of ``git <args>`` run in ``repo``; raises when git fails."""
    done = subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)
    return done.stdout.strip()


def load_module_from_path(path: Path, name: str):
    """The module at ``path``, loaded under ``name``.

    It is registered in ``sys.modules`` before it runs, as an import would, because its
    dataclasses look their module up there.
    """
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def refusal_message(call: Callable[[], object]) -> str:
    """The ``AssertionError`` message ``call`` raises; it is an error when ``call`` raises none."""
    try:
        call()
    except AssertionError as error:
        return str(error)
    raise AssertionError("the call raised no AssertionError")
