#!/usr/bin/env python3
"""
Unit tests for how mimic-plot.py reads a YAML run file.

Covers: the plotter reads every run file the sham package ships, each of which sets
model.seed_all_subhalos, refuses a model key it does not know, reads a whole number written with
leading zeros in decimal, takes a run file's own simulation and input keys over the package's,
reads numbers written without a dot as numbers, and resolves paths, all as Mimic does. Needs no
Mimic output.
"""

import contextlib
import runpy
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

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


def test_leading_zeros_do_not_change_a_number():
    """010 is ten and 08 eight, in the run file and the simulation file, as Mimic reads them."""
    config = yaml.safe_load(SHAM_RUN_FILES[0].read_text())
    package = REPO_ROOT / "simulations" / config["simulation"]["name"] / "simulation_info.yaml"
    simulation = yaml.safe_load(package.read_text())
    config["input"] = {"first_file": "FIRST", "last_file": "LAST"}
    config["modules"]["parameters"]["ShamTargetRedshift"] = "REDSHIFT"
    simulation["simulation"]["box_size"] = "BOX"
    for text, number in (("010", 10), ("08", 8), ("+009", 9), ("-010", -10), ("0", 0)):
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


def read_overridden(config, directory, text_edits=()):
    """Parameters of a run file written from config into directory, with text replacements."""
    text = yaml.safe_dump(config)
    for old, new in text_edits:
        text = text.replace(old, new)
    path = Path(directory) / "run.yaml"
    path.write_text(text)
    return read_run_file(path)


def read_resolved(config, directory):
    """Parameters of a run file written from config, after mimic-plot has resolved its paths."""
    path = Path(directory) / "run.yaml"
    path.write_text(yaml.safe_dump(config))
    engine = runpy.run_path(str(MIMIC_PLOT_DIR / "mimic-plot.py"), run_name="__run_file_test__")
    parameters = engine["MimicParameters"](str(path))
    args = SimpleNamespace(param_file=str(path), use_tex=False, output_dir=None, verbose=False)
    engine["resolve_paths"](parameters, args)
    return parameters.params


def package_run_file():
    """A shipped run file with no input block and the package's own simulation file."""
    config = yaml.safe_load(SHAM_RUN_FILES[0].read_text())
    config.pop("input", None)
    config["simulation"].pop("config", None)
    return config


def test_run_file_keys_override_the_package():
    """Each key the run file may override wins over the package; the other keys keep its values."""
    config = package_run_file()
    base = REPO_ROOT / "simulations" / config["simulation"]["name"] / "simulation_info.yaml"
    package = yaml.safe_load(base.read_text())["simulation"]
    defaults = {
        "BoxSize": package["box_size"]["value"],
        "Hubble_h": package["cosmology"]["hubble_h"],
        "Omega": package["cosmology"]["omega_matter"],
        "OmegaLambda": package["cosmology"]["omega_lambda"],
    }
    # (section, keys of the override, parameter, value written, value expected)
    cases = (
        ("simulation", {"box_size": 7.5}, "BoxSize", None, 7.5),
        ("simulation", {"box_size": {"value": 7.5, "units": "Mpc/h"}}, "BoxSize", None, 7.5),
        ("simulation", {"box_size": "X"}, "BoxSize", "1e-3", 0.001),
        ("simulation", {"cosmology": {"hubble_h": 0.5}}, "Hubble_h", None, 0.5),
        ("simulation", {"cosmology": {"hubble_h": "X"}}, "Hubble_h", "7e-1", 0.7),
        ("simulation", {"cosmology": {"omega_matter": "X"}}, "Omega", "2e-1", 0.2),
        ("simulation", {"cosmology": {"omega_lambda": 0.6}}, "OmegaLambda", None, 0.6),
        ("input", {"simulation_dir": "/nowhere/trees"}, "SimulationDir", None, "/nowhere/trees"),
        (
            "input",
            {"snapshot_list_file": "/nowhere/run.a_list"},
            "FileWithSnapList",
            None,
            "/nowhere/run.a_list",
        ),
    )
    for section, override, key, text, expected in cases:
        run = package_run_file()
        run.setdefault(section, {}).update(override)
        with tempfile.TemporaryDirectory(prefix="mimic_run_file_") as directory:
            params = read_overridden(run, directory, [("X", text)] if text else [])
        assert params[key] == expected, f"{override}: {key} is {params[key]!r}"
        for other, value in defaults.items():
            if other != key:
                assert params[other] == value, f"{override}: {other} is {params[other]!r}"


def test_box_size_in_other_units_is_refused():
    """A box size the plotter would not convert is an error, not a wrong volume."""
    cases = (
        {"value": 7500, "units": "kpc/h"},
        {"value": 62.5, "units": "Mpc/h", "h_convention": "free"},
    )
    for box_size in cases:
        config = yaml.safe_load(SHAM_RUN_FILES[0].read_text())
        config["simulation"]["box_size"] = box_size
        with tempfile.TemporaryDirectory(prefix="mimic_run_file_") as directory:
            try:
                read_overridden(config, directory)
            except RuntimeError as error:
                assert box_size["units"] in str(error), f"{box_size}: {error}"
            else:
                raise AssertionError(f"{box_size} was accepted")


def test_a_bare_plotting_section_is_absent():
    """`plotting:` with no value runs in Mimic, so the plotter reads it too."""
    config = yaml.safe_load(SHAM_RUN_FILES[0].read_text())
    config["plotting"] = None
    with tempfile.TemporaryDirectory(prefix="mimic_run_file_") as directory:
        assert "PlottingProfilePath" not in read_overridden(config, directory)


def test_relative_paths_are_resolved_as_mimic_does():
    """
    Input paths and the output directory are taken from the working directory and
    simulation.config from there or from beside the run file; a path found in neither is taken
    from the repository root.
    """
    name = package_run_file()["simulation"]["name"]
    package = (REPO_ROOT / "simulations" / name / "simulation_info.yaml").read_text()
    repository_list = yaml.safe_load(package)["input"]["snapshot_list_file"]
    with tempfile.TemporaryDirectory(prefix="mimic_run_file_") as directory:
        root = Path(directory).resolve()
        (root / "beside").mkdir()
        (root / "beside" / "simulation.yaml").write_text(package)
        (root / "local.a_list").write_text("0.5\n1.0\n")
        (root / "trees").mkdir()
        (root / "outdir").mkdir()
        # (keys of the override, parameter, expected)
        cases = (
            ({"snapshot_list_file": "local.a_list"}, "FileWithSnapList", root / "local.a_list"),
            ({"snapshot_list_file": "local.a_list"}, "LastSnapshotNr", 1),
            ({"simulation_dir": "trees"}, "SimulationDir", root / "trees"),
            ({}, "FileWithSnapList", REPO_ROOT / repository_list),
            ({}, "OutputDir", root / "outdir"),
        )
        with contextlib.chdir(root):
            for override, key, expected in cases:
                run = package_run_file()
                run["input"] = override
                run["output"]["output_directory"] = "outdir"
                params = read_resolved(run, root / "beside")
                assert str(params[key]) == str(expected), f"{override}: {key} is {params[key]}"

            run = package_run_file()
            run["simulation"]["config"] = "simulation.yaml"
            params = read_overridden(run, root / "beside")
        assert params["TreeType"] == yaml.safe_load(package)["input"]["tree_type"]


def main():
    """Run this file's tests via the shared framework runner."""
    return run_test_suite(
        [
            test_every_shipped_sham_run_file_is_read,
            test_an_unknown_model_key_is_refused,
            test_leading_zeros_do_not_change_a_number,
            test_run_file_keys_override_the_package,
            test_box_size_in_other_units_is_refused,
            test_a_bare_plotting_section_is_absent,
            test_relative_paths_are_resolved_as_mimic_does,
        ],
        "Run file parsing (test_run_file_parsing.py)",
    )


if __name__ == "__main__":
    sys.exit(main())
