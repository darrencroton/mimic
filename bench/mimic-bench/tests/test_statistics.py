"""The import of Mimic's helpers.

The test reads the Mimic checkout the bench lives in; it does not run the executable.
"""

import hashlib
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import mimic_root  # noqa: E402
from mimic_bench.statistics import HELPER_DIRECTORY, load_mimic_helpers  # noqa: E402


def _tree(directory: Path) -> set[tuple[str, float]]:
    """Every path under a directory with its modification time."""
    return {(str(p), p.stat().st_mtime) for p in directory.rglob("*")}


class TestStatistics(unittest.TestCase):
    """Mimic's helper import."""

    def test_helpers_import_writes_nothing(self):
        """Mimic's helpers are executed from their hashed bytes, and nothing is written."""
        root = mimic_root()
        directory = root / HELPER_DIRECTORY
        before = _tree(directory)
        path_before = list(sys.path)
        flag_before = sys.dont_write_bytecode
        helpers = load_mimic_helpers(root)
        self.assertEqual(_tree(directory), before)
        self.assertEqual(sys.path, path_before)
        self.assertEqual(sys.dont_write_bytecode, flag_before)
        self.assertTrue(hasattr(helpers.hdf5_reader, "read_hdf5_snapshot"))
        self.assertTrue(hasattr(helpers.output_schema, "mass_to_msun"))
        self.assertEqual(set(helpers.paths), {"hdf5_reader", "output_schema"})
        for name, path in helpers.paths.items():
            self.assertEqual(helpers.sha256[name], hashlib.sha256(path.read_bytes()).hexdigest())


if __name__ == "__main__":
    unittest.main()
