#!/usr/bin/env python3
"""
Unit tests for how mimic-plot.py reads a YAML run file.

Covers: the plotter reads every run file the sham package ships, each of which sets
model.seed_all_subhalos, refuses a model key it does not know, and reads a whole number written
with leading zeros in decimal, as Mimic does. Needs no Mimic output.
"""

import runpy
import sys
import tempfile
from pathlib import Path

import yaml

MIMIC_PLOT_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = MIMIC_PLOT_DIR.parent.parent
sys.path.insert(0, str(MIMIC_PLOT_DIR))
sys.path.insert(0, str(REPO_ROOT / "tests"))

from framework import run_test_suite

SHAM_RUN_FILES = sorted((REPO_ROOT / "models" / "sham" / "input").glob("*.yaml"))


def read_run_file(path):
    """The parameters mimic-plot.py, whose filename is not importable, takes from a run file."""
    engine = runpy.run_path(str(MIMIC_PLOT_DIR / "mimic-plot.py"), run_name="__run_file_test__")
    return engine["MimicParameters"](str(path)).params


def test_every_shipped_sham_run_file_is_read():
    """Each file sets model.seed_all_subhalos and gives its own output directory and parameters."""
    assert SHAM_RUN_FILES, "the sham package ships no run file"
    for path in SHAM_RUN_FILES:
        config = yaml.safe_load(path.read_text())
        assert config["model"]["seed_all_subhalos"] is True, path.name
        params = read_run_file(path)
        assert params["OutputDir"] == config["output"]["output_directory"], path.name
        assert params["EnabledModules"]["parameters"] == config["modules"]["parameters"], path.name


def test_an_unknown_model_key_is_refused():
    """A key core does not know is refused by name, with model.seed_all_subhalos beside it."""
    config = yaml.safe_load(SHAM_RUN_FILES[0].read_text())
    config["model"]["seed_all_subhaloes"] = True
    with tempfile.TemporaryDirectory(prefix="mimic_run_file_") as directory:
        path = Path(directory) / "unknown_key.yaml"
        path.write_text(yaml.safe_dump(config))
        try:
            read_run_file(path)
        except RuntimeError as error:
            assert str(error) == "Unknown model key(s): seed_all_subhaloes", error
        else:
            raise AssertionError("an unknown model key was accepted")


def test_leading_zeros_do_not_make_a_number_octal():
    """010 is ten in the run file and in the simulation file it names, as strtol(,, 10) reads it."""
    config = yaml.safe_load(SHAM_RUN_FILES[0].read_text())
    package = REPO_ROOT / "simulations" / config["simulation"]["name"] / "simulation_info.yaml"
    simulation = yaml.safe_load(package.read_text())
    config["input"] = {"first_file": "FIRST", "last_file": "LAST"}
    config["modules"]["parameters"]["ShamTargetRedshift"] = "REDSHIFT"
    simulation["simulation"]["box_size"] = "BOX"
    for text, number in (("010", 10), ("+0017", 17), ("-010", -10), ("0", 0), ("10", 10)):
        with tempfile.TemporaryDirectory(prefix="mimic_run_file_") as directory:
            path = Path(directory) / "run.yaml"
            simulation_file = Path(directory) / "simulation.yaml"
            simulation_file.write_text(yaml.safe_dump(simulation).replace("BOX", text))
            config["simulation"]["config"] = str(simulation_file)
            run_text = yaml.safe_dump(config).replace("REDSHIFT", text)
            path.write_text(run_text.replace("FIRST", "0").replace("LAST", text))
            params = read_run_file(path)
        assert params["EnabledModules"]["parameters"]["ShamTargetRedshift"] == number, text
        assert params["LastFile"] == number, text
        assert params["BoxSize"] == number, text


def main():
    """Run this file's tests via the shared framework runner."""
    return run_test_suite(
        [
            test_every_shipped_sham_run_file_is_read,
            test_an_unknown_model_key_is_refused,
            test_leading_zeros_do_not_make_a_number_octal,
        ],
        "Run file parsing (test_run_file_parsing.py)",
    )


if __name__ == "__main__":
    sys.exit(main())
