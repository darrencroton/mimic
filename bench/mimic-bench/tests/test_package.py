"""Package-level contracts: independence from any model, and the command-line entry point."""

import contextlib
import io
import os
import re
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench  # noqa: E402
import mimic_bench.cli as cli  # noqa: E402
from common import BENCH_DIR, MINI_STORE_SPEC  # noqa: E402

FORBIDDEN = re.compile(r"sage16|SfrEfficiency|baldry|StellarMass", re.IGNORECASE)

# A campaign label: a decision, work-item or finding number, a node name, a plan citation.
CAMPAIGN_LABEL = re.compile(
    r"\bD[0-9]{1,2}\b|\bn[0-9]{2}[a-z]?\b|\bT[1-8]\b|finding [0-9]|design entry|PM.s"
    r"|Campaign Manager|plan decision|plan.s decision|[Ss]lice [0-9]|docs/dev"
)


def label_lines(text: str) -> list[str]:
    """The lines of ``text`` that carry a campaign label, as ``number: line``."""
    return [
        f"{number}: {line.strip()}"
        for number, line in enumerate(text.splitlines(), start=1)
        if CAMPAIGN_LABEL.search(line)
    ]


class TestPackage(unittest.TestCase):
    """The package's independence from any model and its command-line entry points."""

    def test_no_module_names_a_model_parameter_property_or_publication(self):
        """Nothing in the package names what a spec declares (the contract's grep, as a test)."""
        offenders = [
            f"{path.name}:{number}: {line.strip()}"
            for path in sorted((BENCH_DIR / "mimic_bench").rglob("*.py"))
            for number, line in enumerate(path.read_text().splitlines(), start=1)
            if FORBIDDEN.search(line)
        ]
        self.assertEqual(offenders, [])

    def test_no_package_text_carries_a_campaign_label(self):
        """No module or README line carries a campaign label; the guard flags a label's line."""
        self.assertEqual(label_lines("A rule, stated plainly.\nThe 90% width."), [])
        self.assertEqual(len(label_lines("A rule, stated plainly.\nIt is D12 here.")), 1)
        offenders = [
            f"{path.name}:{hit}"
            for path in sorted((BENCH_DIR / "mimic_bench").glob("*.py")) + [BENCH_DIR / "README.md"]
            for hit in label_lines(path.read_text())
        ]
        self.assertEqual(offenders, [])

    def test_command_line_reports_version_and_rejects_a_missing_stage(self):
        """``--version`` prints the version; no stage is a usage error with status 2."""
        version = subprocess.run(
            [sys.executable, "-m", "mimic_bench", "--version"],
            cwd=BENCH_DIR,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(version.returncode, 0)
        self.assertIn(mimic_bench.__version__, version.stdout)
        nothing = subprocess.run(
            [sys.executable, "-m", "mimic_bench"],
            cwd=BENCH_DIR,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(nothing.returncode, 2)

    def test_an_unexpected_exception_exits_2_with_its_traceback(self):
        """Any exception a stage does not expect is an error (2), never a refused input (1)."""

        def broken(*args, **kwargs):
            raise RuntimeError("broken on purpose")

        stderr = io.StringIO()
        with mock.patch.object(cli, "run_command", broken), contextlib.redirect_stderr(stderr):
            status = cli.main(["run", "--spec", str(MINI_STORE_SPEC), "--set", "test"])
        self.assertEqual(status, 2)
        self.assertIn("error: internal error:", stderr.getvalue())
        self.assertIn("RuntimeError: broken on purpose", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
