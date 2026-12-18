#!/usr/bin/env python3
"""
Report the Python environment Mimic's tooling runs under, against its pins.

Usage:
    python3 scripts/report_python_env.py

Prints the interpreter and its version against the one named in .python-version,
then each package pinned in requirements.txt with its installed version, marking
any that is missing or differs from the pin. `make info` runs it with the
Makefile's $(PYTHON), so CI logs and bug reports carry the same record.

Exit codes:
    0 - always: this is a report, and `make info` must not fail on it
"""

from __future__ import annotations

import sys
from importlib import metadata
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    required = (REPO_ROOT / ".python-version").read_text().strip()
    running = "%d.%d" % sys.version_info[:2]
    note = "" if running == required else f"  <- Mimic is tested on {required} (.python-version)"
    print(f"Python: {sys.executable} ({sys.version.split()[0]}){note}")

    print("Pinned packages (requirements.txt):")
    for line in (REPO_ROOT / "requirements.txt").read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        name, _, pin = line.partition("==")
        try:
            installed = metadata.version(name)
        except metadata.PackageNotFoundError:
            installed = "not installed"
        mark = "" if installed == pin else f"  <- pinned {pin or line}"
        print(f"  {name}: {installed}{mark}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
