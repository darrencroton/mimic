#!/usr/bin/env python3

"""
Mimic Bench - calibrate a Mimic model against observations, driven by a declared calibration spec.

Usage:
  python bench/mimic-bench/mimic-bench.py <stage> [options]

``--help`` lists the stages and ``<stage> --help`` the options of one; each command's usage,
options and exit statuses are in the *Commands* section of ``bench/mimic-bench/README.md``.
"""

import sys

# The script's own directory is on sys.path, so the package beside it is found.
from mimic_bench.cli import main

if __name__ == "__main__":
    sys.exit(main())
