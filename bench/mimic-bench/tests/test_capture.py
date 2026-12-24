"""Run verification: every check of ``verify_run``, on a run of the real executable and on a
synthetic one.

Every test of :class:`TestVerificationWithMimic` reads one run of ``./mimic`` from the repository
the bench lives in, made once per class from a calibration run file of the test spec's first design
row; the class skips, with the reason, when ``./mimic`` is not built, was built for another model or
simulation, or the box's tree files are absent. :class:`TestSyntheticVerification` runs the same
checks on an output written here as Mimic writes it, so they run where ``./mimic`` cannot.
"""

import dataclasses
import hashlib
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

import h5py
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import (  # noqa: E402
    MINI_STORE_SPEC,
    built_pair,
    class_tmp_path,
    require_mimic_executable,
    tmp_path,
)
from mimic_bench.calibration_spec import load_calibration_spec  # noqa: E402
from mimic_bench.capture import COMPLETION_MARKER, ExpectedRun, verify_run  # noqa: E402
from mimic_bench.design import SUBSTEPS_COLUMN, sobol_design  # noqa: E402
from mimic_bench.runfile import (  # noqa: E402
    PARAMETERS_PATH,
    build_calibration_run_file,
    dump_calibration_run_file,
    get_path,
    parse_template,
)
from mimic_bench.store import row_parameters  # noqa: E402


def _md5(data: bytes) -> str:
    return hashlib.md5(data, usedforsecurity=False).hexdigest()


def verification_cases(expected: ExpectedRun) -> dict[str, tuple[int, ExpectedRun]]:
    """One case per check of ``verify_run``: the text its failure contains, then the exit status
    and the expectation, ``expected`` with one value changed, that make that check fail."""
    name = expected.parameter_names[0]
    cases = {
        "exit status": (1, {}),
        "ModelName": (0, {"model": "another"}),
        "SimulationName": (0, {"simulation": "another"}),
        "FirstFile": (0, {"first_file": 1}),
        "LastFile": (0, {"last_file": 6}),
        "SubSteps": (0, {"substeps": 5}),
        "snapshot": (0, {"snapshot": 36}),
        "names": (0, {"parameter_names": expected.parameter_names[:-1]}),
        f"parameter {name} recorded": (
            0,
            {"parameter_values": {**expected.parameter_values, name: "0.5"}},
        ),
        "parameter_md5_checksum": (0, {"run_file_md5": _md5(b"another run file")}),
    }
    return {
        message: (exit_status, dataclasses.replace(expected, **changes))
        for message, (exit_status, changes) in cases.items()
    }


def assert_each_check_fails(test: unittest.TestCase, output: Path, expected: ExpectedRun) -> None:
    """Assert the run in ``output`` verifies against ``expected`` and fails each of
    :func:`verification_cases` with its own message."""
    result = verify_run(output, 0, expected)
    test.assertTrue(result.verified, result.failures)
    for message, (exit_status, changed) in verification_cases(expected).items():
        with test.subTest(check=message):
            result = verify_run(output, exit_status, changed)
            test.assertFalse(result.verified)
            test.assertTrue(any(message in failure for failure in result.failures), result.failures)


def expected_run(template: dict, document: dict, run_bytes: bytes) -> ExpectedRun:
    """What a run of the calibration run file ``document`` (written as ``run_bytes``) must record:
    the template's parameter names in order with the run file's values, its model, simulation,
    file range, ``SubSteps`` and output file name, and the last snapshot of its list."""
    names = tuple(get_path(template, PARAMETERS_PATH))
    values = get_path(document, PARAMETERS_PATH)
    return ExpectedRun(
        parameter_names=names,
        parameter_values={name: values[name] for name in names},
        model=document["model"]["name"],
        simulation=document["simulation"]["name"],
        first_file=int(document["input"]["first_file"]),
        last_file=int(document["input"]["last_file"]),
        substeps=int(document["SubSteps"]),
        snapshot=int(document["output"]["snapshot_list"][-1]),
        output_filename=document["output"]["output_filename"],
        run_file_md5=_md5(run_bytes),
    )


class TestVerificationWithMimic(unittest.TestCase):
    """``verify_run`` on a run of the real ``./mimic``, made once per class."""

    @classmethod
    def setUpClass(cls):
        """Run the test spec's first design row once; skip when ``./mimic`` cannot run it."""
        root = require_mimic_executable()
        base = class_tmp_path(cls)
        spec = load_calibration_spec(MINI_STORE_SPEC, root)
        cls.template = parse_template(spec.template.read_bytes(), spec.template)
        rows = sobol_design(spec, "test").rows
        cls.output = base / "run" / "output"
        cls.documents = [
            build_calibration_run_file(
                cls.template,
                spec,
                row_parameters(spec, row),
                int(row.value(SUBSTEPS_COLUMN)),
                str(cls.output),
            )
            for row in rows[:2]
        ]
        cls.written = dump_calibration_run_file(cls.documents[0]).encode()
        run_file = base / "run" / "run.yaml"
        run_file.parent.mkdir()
        run_file.write_bytes(cls.written)
        result = subprocess.run(
            ["./mimic", "-q", str(run_file)],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=900,
            check=False,
        )
        log = result.stdout + result.stderr
        if result.returncode != 0:
            raise AssertionError(f"the run failed (exit {result.returncode}): {log[-2000:]}")

    def test_verification_positive_and_negative(self):
        """The run verifies against its own row; it fails against another or a changed one."""
        expected = expected_run(self.template, self.documents[0], self.written)
        assert_each_check_fails(self, self.output, expected)
        other = expected_run(self.template, self.documents[1], self.written)
        result = verify_run(self.output, 0, other)
        self.assertFalse(result.verified)
        self.assertTrue(any("parameter" in failure for failure in result.failures))

    def test_verification_needs_the_completion_marker(self):
        """A run directory without ``metadata/version_info.json`` does not verify."""
        empty = tmp_path(self) / "empty"
        empty.mkdir()
        expected = expected_run(self.template, self.documents[0], self.written)
        result = verify_run(empty, 0, expected)
        self.assertFalse(result.verified)
        self.assertTrue(any("version_info.json" in failure for failure in result.failures))


def write_synthetic_run(output: Path, expected: ExpectedRun) -> None:
    """Write an output that records ``expected`` as Mimic records it: the completion marker with
    the run file's MD5, and a master file whose ``RunProperties`` holds the model, simulation,
    file range and ``SubSteps`` as attributes and the parameters as a table of fixed-length
    strings, beside the snapshot's group."""
    (output / COMPLETION_MARKER).parent.mkdir(parents=True)
    checksum = {"parameter_md5_checksum": expected.run_file_md5}
    marker = {"version": "v", "git_commit": "c", "parameters": checksum}
    (output / COMPLETION_MARKER).write_text(json.dumps(marker))
    table = np.array(
        [(n.encode(), expected.parameter_values[n].encode()) for n in expected.parameter_names],
        dtype=[("param_name", "S256"), ("value", "S256")],
    )
    with h5py.File(output / f"{expected.output_filename}.hdf5", "w") as handle:
        properties = handle.create_group("RunProperties")
        properties.attrs["ModelName"] = np.bytes_(expected.model)
        properties.attrs["SimulationName"] = np.bytes_(expected.simulation)
        properties.attrs["FirstFile"] = np.int32(expected.first_file)
        properties.attrs["LastFile"] = np.int32(expected.last_file)
        properties.attrs["SubSteps"] = np.int32(expected.substeps)
        properties.attrs["BoxSize"] = 62.5
        properties.attrs["Hubble_h"] = 0.73
        properties.create_dataset("Parameters", data=table)
        handle.create_group(f"Snap{expected.snapshot:03d}")


class TestSyntheticVerification(unittest.TestCase):
    """``verify_run``'s checks on a synthetic output, with no ``./mimic``."""

    def test_the_run_verifies_and_each_check_fails_on_its_own(self):
        expected = ExpectedRun(
            parameter_names=("ParameterA", "ParameterB"),
            parameter_values={"ParameterA": "0.05", "ParameterB": "3.0"},
            model="a-model",
            simulation="a-simulation",
            first_file=0,
            last_file=7,
            substeps=10,
            snapshot=63,
            output_filename="model",
            run_file_md5=_md5(b"the run file"),
        )
        output = tmp_path(self) / "output"
        write_synthetic_run(output, expected)
        assert_each_check_fails(self, output, expected)
        result = verify_run(output, 0, expected)
        self.assertEqual((result.version, result.box_size, result.hubble_h), ("v", 62.5, 0.73))


class TestBuiltPair(unittest.TestCase):
    """``built_pair`` reports a valid answer and fails, never skips, on any other."""

    def test_only_a_valid_answer_is_accepted(self):
        good = 'echo \'{"model": "m", "simulation": "s"}\''
        cases = {
            "a valid pair": (good, ("m", "s")),
            "a non-zero exit": ("echo oops >&2; exit 3", "exit status 3"),
            "a signal": ("kill -SEGV $$", "exit status -11"),
            "malformed JSON": ("echo not-json", "not a JSON object"),
            "a missing field": ('echo \'{"model": "m"}\'', "not a JSON object"),
            "a non-string field": ('echo \'{"model": "m", "simulation": 3}\'', "non-empty strings"),
            "an empty field": ('echo \'{"model": "", "simulation": "s"}\'', "non-empty strings"),
        }
        for name, (body, expected) in cases.items():
            with self.subTest(name):
                executable = tmp_path(self) / "mimic"
                executable.write_text(f"#!/bin/sh\n{body}\n")
                executable.chmod(0o755)
                if isinstance(expected, tuple):
                    self.assertEqual(built_pair(executable), expected)
                else:
                    with self.assertRaisesRegex(AssertionError, expected) as raised:
                        built_pair(executable)
                    self.assertIn("rebuild it with make", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
