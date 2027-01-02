#!/usr/bin/env python3
"""
Files a model package keeps from its parent stay the same as the parent's.

A package begun as a copy of another may list, in ``models/<package>/kept_from_parent.yaml``, the
files that are still the parent's, unchanged but for the package's name. This test reads every
such file, whichever package pair is selected, and checks that each listed pair still holds the
same bytes once ``<package>_`` is read as the parent's module prefix and ``<package>`` as the
parent's name in the package's copy. It needs no build and no data.

Run with: python3 tests/integration/test_kept_from_parent.py
"""

import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from framework import TestNotApplicable, run_test_suite  # noqa: E402

MODELS = Path(__file__).resolve().parents[2] / "models"
LIST_NAME = "kept_from_parent.yaml"
KEYS = {"parent", "parent_module_prefix", "files"}


def list_problems(list_path):
    """Return one line for each thing wrong with one package's list, naming the file or pair."""
    package = list_path.parent.name
    label = f"models/{package}/{LIST_NAME}"
    declared = yaml.safe_load(list_path.read_text(encoding="utf-8"))
    if not isinstance(declared, dict) or set(declared) != KEYS:
        return [f"{label}: the keys must be exactly {sorted(KEYS)}"]
    parent, prefix, pairs = (declared[key] for key in ("parent", "parent_module_prefix", "files"))
    packages = {path.name for path in MODELS.iterdir() if path.is_dir()}
    if not isinstance(parent, str) or parent not in packages - {package}:
        return [f"{label}: parent {parent!r} is not another model package"]
    if not isinstance(prefix, str) or not prefix:
        return [f"{label}: parent_module_prefix must be a name, not {prefix!r}"]
    if not isinstance(pairs, list) or not pairs:
        return [f"{label}: files must be a list of pairs"]

    problems = []
    for pair in pairs:
        if not (
            isinstance(pair, list) and len(pair) == 2 and all(isinstance(p, str) for p in pair)
        ):
            problems.append(f"{label}: not a pair of paths: {pair!r}")
            continue
        if any(Path(p).is_absolute() or ".." in Path(p).parts for p in pair):
            problems.append(f"{label}: a path must be relative, without '..': {pair!r}")
            continue
        own, theirs = MODELS / package / pair[0], MODELS / parent / pair[1]
        missing = [str(p.relative_to(MODELS.parent)) for p in (own, theirs) if not p.is_file()]
        if missing:
            problems.append(f"{label}: listed file does not exist: {', '.join(missing)}")
            continue
        renamed = own.read_bytes()
        for old, new in ((f"{package}_", f"{prefix}_"), (package, parent)):
            renamed = renamed.replace(old.encode(), new.encode())
        if renamed != theirs.read_bytes():
            problems.append(
                f"{label}: models/{package}/{pair[0]} differs from models/{parent}/{pair[1]}"
            )
    return problems


def test_files_kept_from_the_parent_are_unchanged():
    """Every pair of every package's list matches, and every listed file exists."""
    lists = sorted(MODELS.glob(f"*/{LIST_NAME}"))
    if not lists:
        raise TestNotApplicable(f"no model package has a {LIST_NAME}")
    problems = [line for path in lists for line in list_problems(path)]
    # The runner reports a failure's first line, so the first problem leads
    assert not problems, (
        f"{problems[0]} ({len(problems)} in all)\n"
        + "\n".join(problems[1:])
        + "\nApply the change to both files, or remove the pair if the two now differ on purpose."
    )


if __name__ == "__main__":
    sys.exit(
        run_test_suite(
            [test_files_kept_from_the_parent_are_unchanged],
            "Files Kept From The Parent (test_kept_from_parent.py)",
        )
    )
