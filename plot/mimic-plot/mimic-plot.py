#!/usr/bin/env python3

"""
Mimic Plotting Tool - Master plotting script for Mimic galaxy evolution framework output

Usage:
  python mimic-plot.py --param-file=<param_file> [options]

Options:
  --param-file=<file>    Mimic parameter file (required)
  --first-file=<num>     First file to read [default: 0]
  --last-file=<num>      Last file to read [default: use LastFile from param file]
  --snapshot=<num>       Process only this snapshot number
  --all-snapshots        Process all available snapshots
  --evolution-plots      Generate evolution plots only
  --snapshot-plots       Generate snapshot plots only
  --output-dir=<dir>     Output directory for plots [default: <OutputDir>/plots]
  --format=<format>      Output format (.png, .pdf) [default: .png]
  --plots=<list>         Comma-separated list of plots to generate
                         [default: all available plots]
  --use-tex              Use LaTeX for text rendering (not recommended)
  --verbose, -v          Show detailed output including skipped plots
  --quiet, -q            Show minimal output (only summary)
  --help                 Show this help message

Note: By default, both snapshot and evolution plots are generated if neither
      --evolution-plots nor --snapshot-plots is specified.
"""

import argparse
import glob
import importlib
import os
import re
import sys
from pathlib import Path

import matplotlib

# Figures are only saved, never shown: use the display-free Agg backend unless MPLBACKEND is set.
if not os.environ.get("MPLBACKEND"):
    matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402  (backend must be chosen before pyplot loads)
import numpy as np
from tqdm import tqdm

# Import HDF5 reader module (optional dependency)
try:
    import hdf5_reader

    HDF5_AVAILABLE = True
except ImportError:
    HDF5_AVAILABLE = False
    print("Warning: h5py not available. HDF5 format reading will not be supported.")

# >>> SAGE-NATIVE-HDF5 (isolated add-on) >>>
# Optional reader for native sage-model HDF5 output (different on-disk layout
# from Mimic HDF5). Enabled by `--input-format=sage-hdf5`. Remove this block
# and the matching markers below to drop SAGE-native support.
try:
    import sage_native_hdf5

    SAGE_NATIVE_AVAILABLE = sage_native_hdf5.H5PY_AVAILABLE
    SageNativeWidthError = sage_native_hdf5.SageNativeWidthError
except ImportError:
    SAGE_NATIVE_AVAILABLE = False

    class SageNativeWidthError(Exception):
        """Stands in for the add-on's refusal, which cannot be raised without the add-on."""


# <<< SAGE-NATIVE-HDF5 <<<

from figure_package import load_figure_package
from output_schema import dtype_from_schema, load_schema, units_from_schema

# Import shared output utilities
from output_utils import colour_enabled, error, warn

# Import the SnapshotRedshiftMapper
from snapshot_redshift_mapper import SnapshotRedshiftMapper, read_expansion_factors

REPO_ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT_PLOTS = []
EVOLUTION_PLOTS = []
PLOT_REQUIREMENTS = {}
EVOLUTION_PLOT_FIELDS = {}
PLOT_FUNCS = {}
PLOT_PROFILE = {}
PROFILE_PLOTS = {"snapshot": None, "evolution": None}
check_required_properties = None
#: Figures that raised in this run: name -> the error. Any entry makes the exit status 1.
FAILED_PLOTS = {}


class PartitionReadError(Exception):
    """A binary output partition that exists could not be read whole."""


def print_banner(param_file, quiet=False):
    """Print a coloured Mimic PLOT ASCII banner and basic run context."""

    if colour_enabled():
        reset = "\x1b[0m"
        # Match the C run_log.c banner colours
        magenta = "\x1b[95m"
        blue = "\x1b[94m"
        cyan = "\x1b[96m"
        green = "\x1b[92m"
        yellow = "\x1b[93m"
        bold = "\x1b[1m"
    else:
        reset = magenta = blue = cyan = green = yellow = bold = ""

    # Skip ASCII art in quiet mode, but keep informational lines
    if not quiet:
        print(
            f"{bold}{magenta}    __  ___  ____  __  ___  ____  ______       ____    __     ___    ______{reset}"
        )
        print(
            f"{blue}   /  |/  / /  _/ /  |/  / /  _/ / ____/      / __ \\  / /    / __ \\ /_  __/{reset}"
        )
        print(
            f"{cyan}  / /|_/ /  / /  / /|_/ /  / /  / /          / /_/ / / /    / / / /  / /   {reset}"
        )
        print(
            f"{green} / /  / / _/ /  / /  / / _/ /  / /___       / ____/ / /___ / /_/ /  / /    {reset}"
        )
        print(
            f"{yellow}/_/  /_/ /___/ /_/  /_/ /___/  \\____/      /_/     /_____/ \\____/  /_/     {bold}{reset}\n"
        )

    print(f"{bold}Mimic Galaxy Evolution Plotting Tool{reset}")
    print(f"Parameter file : {param_file}")


def print_phase(title):
    """Print a simple phase header similar to Mimic run phases."""

    if colour_enabled():
        cyan = "\x1b[1;36m"
        reset = "\x1b[0m"
    else:
        cyan = reset = ""

    print("")
    print("=" * 63)
    print(f"{cyan}{title}{reset}")
    print("=" * 63)


def get_dtype(output_path):
    """
    Return the NumPy dtype for Mimic binary halo data.

    The dtype is read from metadata/output_schema.json written by the Mimic run
    that produced the output. This keeps plotting tied to the exact model schema
    used for the data, even when the repository has since changed.
    """
    return dtype_from_schema(load_schema(output_path), binary=True)


def _numeric_suffix(value, prefix="", suffix=""):
    """Return the numeric suffix in value, or None when it does not match."""
    if prefix and not value.startswith(prefix):
        return None
    if suffix and not value.endswith(suffix):
        return None

    end = len(value) - len(suffix) if suffix else len(value)
    token = value[len(prefix) : end]
    return int(token) if token.isdigit() else None


def _sort_paths_by_partition_id(paths, id_for_path):
    """Return paths with numeric partition ids, sorted by id."""
    keyed_paths = []
    for path in paths:
        partition_id = id_for_path(path)
        if partition_id is not None:
            keyed_paths.append((partition_id, path))
    return [path for _, path in sorted(keyed_paths)]


def _binary_partition_id(path, model_path):
    prefix = f"{os.path.basename(model_path)}_"
    return _numeric_suffix(os.path.basename(path), prefix=prefix)


def _hdf5_partition_id(path, base_name):
    prefix = f"{base_name}_"
    return _numeric_suffix(os.path.basename(path), prefix=prefix, suffix=".hdf5")


def _discover_binary_partition_files(model_path):
    pattern = f"{model_path}_*"
    return _sort_paths_by_partition_id(
        glob.glob(pattern), lambda path: _binary_partition_id(path, model_path)
    )


def _discover_hdf5_partition_files(dir_path, base_name):
    pattern = os.path.join(dir_path, f"{base_name}_*.hdf5")
    return _sort_paths_by_partition_id(
        glob.glob(pattern), lambda path: _hdf5_partition_id(path, base_name)
    )


def _tree_uses_enumerated_output(params):
    tree_type = str(params.get("TreeType", "")).lower()
    return tree_type.startswith("consistent_trees")


def resolve_relative_path(path, param_file_path):
    """
    Resolve a run-configuration path relative to the Mimic repository root.

    Args:
        path: Path to resolve (can be relative or absolute)
        param_file_path: Active run file path, retained for the caller API

    Returns:
        Resolved absolute path
    """
    if os.path.isabs(path):
        return path

    relative_part = path[2:] if path.startswith("./") else path
    resolved_path = REPO_ROOT / relative_part

    return os.path.abspath(resolved_path)


def resolve_run_path(path):
    """
    Resolve a data path of the run (output_directory, simulation_dir, snapshot_list_file).

    Mimic opens it from its working directory; a relative path that does not exist there is
    taken from the repository root.
    """
    if os.path.exists(path):
        return os.path.abspath(path)
    return resolve_relative_path(path, None)


def resolve_config_path(path, param_file_path):
    """
    Resolve simulation.config as Mimic does: the path as given if it is a file (from the working
    directory), else beside the run file. The repository root is tried last.
    """
    if os.path.isfile(path):
        return os.path.abspath(path)
    beside = os.path.join(os.path.dirname(param_file_path), path)
    if os.path.isfile(beside):
        return beside
    return resolve_relative_path(path, param_file_path)


def validate_required_params(params, required_params, context=""):
    """
    Validate that required parameters are present.

    Args:
        params: Dictionary of parameters to validate
        required_params: List of required parameter names
        context: Optional context string for error message

    Returns:
        List of missing parameter names (empty if all present)
    """
    missing = [p for p in required_params if p not in params]
    if missing:
        context_str = f" for {context}" if context else ""
        error(f"Required parameters missing from parameter file{context_str}: {', '.join(missing)}")
    return missing


def configure_figure_package(params, param_file, verbose=False):
    """Load the active model's figure package and registry."""
    global SNAPSHOT_PLOTS, EVOLUTION_PLOTS, PLOT_REQUIREMENTS, PLOT_FUNCS
    global EVOLUTION_PLOT_FIELDS
    global check_required_properties

    model_path = params.get("ModelPath")
    if not model_path:
        raise RuntimeError("model.name is required for figure discovery")

    plots_dir = Path(resolve_relative_path(model_path, param_file)) / "plots"
    if not plots_dir.exists():
        raise RuntimeError(f"Model plots directory not found: {plots_dir}")

    figures = load_figure_package(plots_dir)

    SNAPSHOT_PLOTS = list(getattr(figures, "SNAPSHOT_PLOTS", []))
    EVOLUTION_PLOTS = list(getattr(figures, "EVOLUTION_PLOTS", []))
    PLOT_REQUIREMENTS = dict(getattr(figures, "PLOT_REQUIREMENTS", {}))
    EVOLUTION_PLOT_FIELDS = dict(getattr(figures, "EVOLUTION_PLOT_FIELDS", {}))
    PLOT_FUNCS = dict(getattr(figures, "PLOT_FUNCS", {}))
    check_required_properties = figures.check_required_properties

    if verbose:
        print(f"Loaded figure package from {plots_dir}")


def merge_profile(base, override):
    """Recursively merge plot profile dictionaries."""
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = merge_profile(merged[key], value)
        else:
            merged[key] = value
    return merged


def read_profile_file(path, chain=None):
    """Read one profile file and resolve its inherited profiles.

    Relative ``inherits`` entries are resolved from the directory containing the
    profile file that declares them.

    ``chain`` is the ordered list of ancestor profile paths on the current
    inheritance branch. Each inherited entry is resolved on its own branch, so
    a diamond (two parents sharing a common grandparent) is not mistaken for a
    cycle; only a genuine ancestor repeat raises an error.
    """
    import yaml

    profile_path = Path(path).resolve()
    chain = chain or []
    if profile_path in chain:
        cycle = " -> ".join(str(p) for p in chain + [profile_path])
        raise RuntimeError(f"Plot profile inheritance cycle: {cycle}")
    branch = chain + [profile_path]

    with open(profile_path, "r") as f:
        profile = yaml.safe_load(f) or {}

    merged = {}
    for inherited in profile.get("inherits", []) or []:
        inherited_path = Path(inherited)
        if not inherited_path.is_absolute():
            inherited_path = profile_path.parent / inherited
        merged = merge_profile(merged, read_profile_file(inherited_path, branch))

    profile.pop("inherits", None)
    return merge_profile(merged, profile)


def configure_plot_profile(params, param_file, verbose=False):
    """Load and apply the active plot profile stack."""
    global PLOT_PROFILE, PROFILE_PLOTS

    profile_paths = [REPO_ROOT / "plot/mimic-plot/profiles/default.yaml"]

    model_path = params.get("ModelPath")
    if model_path:
        model_default = (
            Path(resolve_relative_path(model_path, param_file)) / "plots/profiles/default.yaml"
        )
        if model_default.exists():
            profile_paths.append(model_default)

    simulation_path = params.get("SimulationPath")
    if simulation_path:
        simulation_profile = (
            Path(resolve_relative_path(simulation_path, param_file)) / "plot_profile.yaml"
        )
        if simulation_profile.exists():
            profile_paths.append(simulation_profile)

    simulation_name = params.get("SimulationName")
    if model_path and simulation_name:
        model_simulation_profile = (
            Path(resolve_relative_path(model_path, param_file))
            / "plots/profiles"
            / f"{simulation_name}_plot_profile.yaml"
        )
        if model_simulation_profile.exists():
            profile_paths.append(model_simulation_profile)

    configured_profile = params.get("PlottingProfilePath")
    if configured_profile:
        profile_paths.append(Path(resolve_relative_path(configured_profile, param_file)))

    profile = {}
    for profile_path in profile_paths:
        if not profile_path.exists():
            raise RuntimeError(f"Plot profile not found: {profile_path}")
        profile = merge_profile(profile, read_profile_file(profile_path))

    # Run-YAML plotting overrides are the most specific layer and win over every
    # profile file (output -> model default -> simulation -> configured profile).
    run_overrides = params.get("PlottingOverrides") or {}
    if run_overrides:
        profile = merge_profile(profile, run_overrides)

    plots = profile.get("plots", {})
    PROFILE_PLOTS = {
        "snapshot": plots.get("snapshot"),
        "evolution": plots.get("evolution"),
    }
    PLOT_PROFILE = profile
    params["PlotProfile"] = profile

    if verbose:
        loaded = ", ".join(str(path) for path in profile_paths)
        print(f"Loaded plot profiles: {loaded}")


def read_mimic_yaml(path):
    """
    A YAML file that Mimic reads too, with leading zeros ignored in a whole number, as Mimic does.

    PyYAML follows YAML 1.1, where a leading zero means octal: 010 would be 8, and 08 text.
    """
    import yaml

    class DecimalLoader(yaml.SafeLoader):
        """SafeLoader, but for a whole number with leading zeros."""

    def construct_int(loader, node):
        digits = loader.construct_scalar(node).lstrip("+-")
        if digits.startswith("0") and digits.isdecimal():
            return int(node.value, 10)
        return loader.construct_yaml_int(node)

    int_tag = "tag:yaml.org,2002:int"
    DecimalLoader.add_implicit_resolver(int_tag, re.compile(r"[-+]?0[0-9]+$"), list("-+0"))
    DecimalLoader.add_constructor(int_tag, construct_int)
    with open(path, "r") as f:
        return yaml.load(f, Loader=DecimalLoader) or {}  # a SafeLoader subclass


class MimicParameters:
    """Class to parse and store Mimic parameter file settings."""

    # Comment markers used in Mimic parameter files
    COMMENT_MARKERS = ("%", "#", ";")

    def __init__(self, param_file):
        """Initialize with parameter file path."""
        self.param_file = os.path.abspath(param_file)
        self.params = {}

        # Detect format by extension
        if param_file.endswith(".yaml") or param_file.endswith(".yml"):
            self.parse_yaml_file()
        else:
            self.parse_param_file()

    def parse_param_file(self):
        """Parse the Mimic parameter file."""
        if not os.path.exists(self.param_file):
            raise FileNotFoundError(f"Parameter file not found: {self.param_file}")

        # Check for snapshot output list line
        output_snapshots = []

        # Parse the parameter file
        with open(self.param_file, "r") as f:
            for line in f:
                # Skip empty lines and full comment lines
                stripped_line = line.strip()
                if not stripped_line or any(
                    stripped_line.startswith(marker) for marker in self.COMMENT_MARKERS[:2]
                ):
                    continue

                # Legacy SAGE .par files may list snapshots with a leading arrow
                # (e.g. "-> 63 37 32 27 23 20 18 16").
                if stripped_line.startswith("->"):
                    snapshot_list = stripped_line.split("->")[1].strip().split()
                    output_snapshots = [int(snap) for snap in snapshot_list]
                    self.params["OutputSnapshots"] = output_snapshots
                    continue

                # Parse key-value pairs
                if "=" in line:
                    # Standard equals-separated key-value
                    parts = line.split("=")
                    key = parts[0].strip()
                    value_part = parts[1].strip()
                else:
                    # Handle space-separated key-value pairs (common in parameter files)
                    parts = line.split(None, 1)  # Split on whitespace, max 1 split
                    if len(parts) >= 2:
                        key = parts[0].strip()
                        value_part = parts[1].strip()
                    else:
                        continue  # Skip lines that don't match our format

                # Handle inline comments - crucial to remove them before type conversion
                # Check for comment markers and take the earliest one
                comment_positions = [
                    pos for marker in self.COMMENT_MARKERS if (pos := value_part.find(marker)) != -1
                ]

                if comment_positions:
                    # Take everything before the first comment marker
                    first_comment_pos = min(comment_positions)
                    value = value_part[:first_comment_pos].strip()
                else:
                    value = value_part

                # Clean the value - especially important for paths
                value = value.strip()

                # Convert to appropriate type
                if value.lstrip("-").isdigit():
                    value = int(value)
                elif self._is_float(value):
                    value = float(value)
                elif key in ["OutputDir", "SimulationDir"]:
                    # Ensure directory paths are properly formatted
                    value = value.strip('"').strip("'")
                    # Make sure directory paths have a trailing slash
                    if value and not value.endswith("/"):
                        value = value + "/"
                elif key in ["FileWithSnapList"]:
                    # Ensure file paths are properly formatted
                    value = value.strip('"').strip("'")
                    # Don't add trailing slash to file paths

                self.params[key] = value

        if "FirstFile" in self.params and "LastFile" in self.params:
            self.params["NumSimulationTreeFiles"] = (
                self.params["LastFile"] - self.params["FirstFile"] + 1
            )
            # For .par format there is no separate simulation-extent concept; the
            # specified file range is the full volume being analysed.
            self.params["SimulationTotalTreeFiles"] = self.params["NumSimulationTreeFiles"]
        elif "NumSimulationTreeFiles" not in self.params:
            error("Could not determine NumSimulationTreeFiles, check FirstFile and LastFile")
            sys.exit(1)

    def parse_yaml_file(self):
        """Parse YAML format parameter file."""
        config = read_mimic_yaml(self.param_file)

        model_config = config.get("model") or {}
        simulation_config_run = config.get("simulation") or {}
        unknown_model_keys = set(model_config) - {"name", "seed_all_subhalos"}
        unknown_simulation_keys = set(simulation_config_run) - {
            "name",
            "config",
            "cosmology",
            "box_size",
            "particle_mass",
            "unique_galaxy_id_multiplier",
        }
        if unknown_model_keys:
            keys = ", ".join(sorted(unknown_model_keys))
            raise RuntimeError(f"Unknown model key(s): {keys}")
        if unknown_simulation_keys:
            keys = ", ".join(sorted(unknown_simulation_keys))
            raise RuntimeError(f"Unknown simulation key(s): {keys}")

        model_name = model_config.get("name", "")
        simulation_name = simulation_config_run.get("name", "")
        model_path = f"models/{model_name}" if model_name else ""
        simulation_path = f"simulations/{simulation_name}" if simulation_name else ""
        simulation_config_path = simulation_config_run.get("config", "")
        if not simulation_config_path and simulation_path:
            simulation_config_path = f"{simulation_path}/simulation_info.yaml"

        sim_config = {}
        if simulation_config_path:
            sim_config_path = resolve_config_path(simulation_config_path, self.param_file)
            sim_config = read_mimic_yaml(sim_config_path)

        if model_config:
            self.params["ModelName"] = model_name
            self.params["ModelPath"] = model_path
            self.params["ModelPropertiesPath"] = (
                f"{model_path}/model_properties.yaml" if model_path else ""
            )

        if simulation_config_run:
            self.params["SimulationName"] = simulation_name
            self.params["SimulationPath"] = simulation_path
            self.params["SimulationConfigPath"] = simulation_config_path
            self.params["SimulationHaloPropertiesPath"] = (
                f"{simulation_path}/halo_properties.yaml" if simulation_path else ""
            )

        if config.get("plotting") is not None:
            self.params["PlottingProfilePath"] = config["plotting"].get("profile", "")
            # Any other keys under `plotting` are inline run overrides applied as
            # the most specific profile layer (see configure_plot_profile).
            self.params["PlottingOverrides"] = {
                key: value for key, value in config["plotting"].items() if key != "profile"
            }

        # Flatten hierarchical YAML structure
        # Output section
        if "output" in config:
            output_snapshots = config["output"].get("snapshot_list", [])
            self.params["OutputFileBaseName"] = config["output"].get("output_filename", "model")
            self.params["OutputDir"] = config["output"].get("output_directory", "./")
            self.params["OutputFormat"] = config["output"].get("output_format", "binary")
            self.params["NumOutputs"] = len(output_snapshots)
            self.params["OutputSnapshots"] = output_snapshots

        # Input and simulation keys: the simulation package's values, then the run file's own,
        # key by key, which is the precedence Mimic gives them.
        package_input = sim_config.get("input") or {}
        input_config = {**package_input, **(config.get("input") or {})}
        if input_config:
            self.params["FirstFile"] = input_config.get("first_file", 0)
            self.params["LastFile"] = input_config.get("last_file", 0)
            self.params["TreeName"] = input_config.get("tree_name", "")
            self.params["TreeType"] = input_config.get("tree_type", "lhalo_binary")
            self.params["SimulationDir"] = resolve_run_path(
                input_config.get("simulation_dir", "./")
            )
            a_list_path = input_config.get("snapshot_list_file", "")
            if a_list_path:
                a_list_path = resolve_run_path(a_list_path)
            self.params["FileWithSnapList"] = a_list_path

            # Full simulation file count — denominator for volume fraction
            self.params["SimulationTotalTreeFiles"] = (
                package_input.get("last_file", 0) - package_input.get("first_file", 0) + 1
            )

            # Files actually processed — numerator for volume fraction
            self.params["NumSimulationTreeFiles"] = (
                self.params["LastFile"] - self.params["FirstFile"] + 1
            )

            if os.path.isfile(a_list_path):
                num_snapshots = len(read_expansion_factors(a_list_path))
                self.params["LastSnapshotNr"] = num_snapshots - 1
                if not self.params["OutputSnapshots"]:
                    self.params["OutputSnapshots"] = list(range(num_snapshots))
                    self.params["NumOutputs"] = num_snapshots

        def scalar_value(value):
            if isinstance(value, dict):
                return value.get("value", 0.0)
            return value

        package_simulation = sim_config.get("simulation") or {}
        simulation_config = {**package_simulation, **simulation_config_run}
        cosmology = {
            **(package_simulation.get("cosmology") or {}),
            **(simulation_config_run.get("cosmology") or {}),
        }
        # float(): a number written without a dot (1e-3) is text to PyYAML and a number to Mimic.
        if "box_size" in simulation_config:
            box_size = simulation_config["box_size"]
            if isinstance(box_size, dict) and (
                box_size.get("units") != "Mpc/h"
                or box_size.get("h_convention", "carried") != "carried"
            ):
                raise RuntimeError(
                    f"simulation.box_size has units {box_size.get('units')!r} and h_convention "
                    f"{box_size.get('h_convention', 'carried')!r}; the plotter reads Mpc/h with "
                    "h carried only"
                )
            self.params["BoxSize"] = float(scalar_value(box_size))
        if "particle_mass" in simulation_config:
            self.params["PartMass"] = float(scalar_value(simulation_config["particle_mass"]))
        if cosmology:
            self.params["Omega"] = float(cosmology.get("omega_matter", 0.0))
            self.params["OmegaLambda"] = float(cosmology.get("omega_lambda", 0.0))
            self.params["Hubble_h"] = float(cosmology.get("hubble_h", 0.0))

        # Modules section: figures read the run's module parameters from it.
        if "modules" in config:
            self.params["EnabledModules"] = config["modules"]

    def _is_float(self, value):
        """Check if a string can be converted to float."""
        try:
            float(value)
            return True
        except ValueError:
            return False

    def get(self, key, default=None):
        """Get a parameter value."""
        return self.params.get(key, default)

    def __getitem__(self, key):
        """Allow dictionary-like access to parameters."""
        return self.params[key]

    def __contains__(self, key):
        """Check if a parameter exists."""
        return key in self.params


def setup_matplotlib(use_tex=False):
    """Set up matplotlib with standard settings."""
    matplotlib.rcdefaults()
    plt.rc("xtick", labelsize="x-large")
    plt.rc("ytick", labelsize="x-large")
    plt.rc("lines", linewidth="2.0")
    plt.rc("legend", numpoints=1, fontsize="x-large")

    # Only use LaTeX if explicitly requested
    if use_tex:
        try:
            plt.rc("text", usetex=True)
            print("LaTeX rendering enabled for text")
        except Exception as e:
            print(f"Warning: Could not enable LaTeX: {e}")
            # Fall back to regular text rendering
            plt.rc("text", usetex=False)
    else:
        # Explicitly disable LaTeX
        plt.rc("text", usetex=False)

    # Set up nice math rendering even without LaTeX
    plt.rcParams["mathtext.fontset"] = "dejavusans"
    plt.rcParams["mathtext.default"] = "regular"


def scale_volume_by_file_fraction(box_size, params, good_files, verbose=False):
    """Return the comoving box volume scaled by the fraction of files actually read.

    NumSimulationTreeFiles reflects any first_file/last_file overrides from the run
    YAML; SimulationTotalTreeFiles is always the full simulation extent from
    simulation_info.yaml. Shared by the binary and HDF5 readers so both normalize
    identically.
    """
    volume = box_size**3.0
    if "NumSimulationTreeFiles" in params and "SimulationTotalTreeFiles" in params:
        total_files = params["SimulationTotalTreeFiles"]
        if total_files > 0:
            volume = volume * good_files / total_files
            if verbose:
                print(
                    f"  Volume fraction: {good_files}/{total_files} = {good_files/total_files:.4f}"
                )
                print(f"  Adjusted volume: {volume:.2f} (Mpc/h)³")
    return volume


def build_metadata(hubble_h, box_size, volume, ngals, good_files, ntrees=0, schema_units=None):
    """Assemble the (galaxies, volume, metadata) third element returned by the readers."""
    return {
        "hubble_h": hubble_h,
        "box_size": box_size,
        "volume": volume,
        "ntrees": ntrees,
        "ngals": ngals,
        "good_files": good_files,
        "schema_units": schema_units or {},
    }


def _read_whole(fin, dtype, count, fname, what):
    """Read exactly ``count`` items from a partition, or raise PartitionReadError."""
    try:
        values = np.fromfile(fin, dtype, count)
    except OSError as e:
        raise PartitionReadError(f"{fname}: could not read the {what}: {e}") from e
    if len(values) != count:
        raise PartitionReadError(f"{fname}: short read of the {what}: {len(values)} of {count}")
    return values


def read_data(
    model_path, first_file, last_file, params=None, verbose=False, quiet=False, fields=None
):
    """
    Read galaxy data from Mimic output files.

    Args:
        model_path: Path to model files
        first_file: First file number to read
        last_file: Last file number to read
        params: Dictionary with Mimic parameters
        verbose: Enable verbose output
        quiet: Suppress all output
        fields: Galaxy fields to read, or None (default) for the full record.
            Honoured by the HDF5 reader only; the binary and SAGE-native readers
            always return complete records.

    Returns:
        Tuple containing:
            - Numpy recarray of galaxy data
            - Volume of the simulation
            - Dictionary of metadata
    """
    if verbose:
        print(f"Reading galaxy data from {model_path}")
    # Get required parameters from the parameter file
    if not params:
        error("Parameter dictionary is required.")
        sys.exit(1)

    # Ensure required parameters exist
    if validate_required_params(params, ["Hubble_h", "BoxSize"], "galaxy data reading"):
        sys.exit(1)

    hubble_h = params["Hubble_h"]
    box_size = params["BoxSize"]

    # >>> SAGE-NATIVE-HDF5 (isolated add-on) >>>
    # Route to the SAGE-native reader before any Mimic-format checks so the
    # OutputFormat value in the parameter file does not interfere.
    if params.get("_input_format") == "sage-hdf5":
        if not SAGE_NATIVE_AVAILABLE:
            print(
                "ERROR: --input-format=sage-hdf5 requires h5py. " "Install with: pip install h5py"
            )
            sys.exit(1)
        return sage_native_hdf5.read_data_sage_native(
            model_path, first_file, last_file, params, verbose, quiet
        )
    # <<< SAGE-NATIVE-HDF5 <<<

    output_format = params.get("OutputFormat", "binary")
    if isinstance(output_format, str):
        output_format = output_format.lower()

    if output_format == "hdf5":
        if not HDF5_AVAILABLE:
            error(
                "OutputFormat=hdf5 specified in parameter file, but h5py is not installed. "
                "Install with: pip install h5py"
            )
            sys.exit(1)

        if verbose:
            print("Using HDF5 format reader")
        return read_data_hdf5(model_path, first_file, last_file, params, verbose, quiet, fields)

    if verbose:
        print("Using binary format reader")
        print(f"Looking for galaxy files with base: {model_path}")

    dir_path = os.path.dirname(model_path)
    base_name = os.path.basename(model_path)

    pattern = os.path.join(dir_path, f"{base_name}_*")
    enumerated_output = _tree_uses_enumerated_output(params)

    if verbose:
        print(f"  Trying output partition pattern: {pattern}")

    if enumerated_output:
        files_to_read = _discover_binary_partition_files(model_path)
    else:
        files_to_read = [f"{model_path}_{fnr}" for fnr in range(first_file, last_file + 1)]

    existing_files = [path for path in files_to_read if os.path.isfile(path)]
    if existing_files:
        if verbose:
            print(f"Found {len(existing_files)} output partition file(s).")
            for f in existing_files[:5]:  # Show first 5 files
                print(f"  {f}")
            if len(existing_files) > 5:
                print(f"  ... and {len(existing_files) - 5} more")
    else:
        warn(f"No files found matching the pattern {base_name}_*")

    galdesc = get_dtype(dir_path)

    tot_ntrees = 0
    tot_ngals = 0
    partitions = []  # (path, ntrees, ngalaxies) of each partition found

    if verbose:
        print(f"Determining storage requirements for {len(files_to_read)} output partition(s)...")

    file_iterator = tqdm(files_to_read, desc="Counting galaxies") if verbose else files_to_read
    for fname in file_iterator:
        if not os.path.isfile(fname):
            continue

        try:
            with open(fname, "rb") as fin:
                header = _read_whole(fin, np.int32, 2, fname, "header")
                size = os.fstat(fin.fileno()).st_size
        except OSError as e:
            raise PartitionReadError(f"Error reading file {fname}: {e}") from e
        ntrees, ntotgals = int(header[0]), int(header[1])
        # A run that is killed leaves a zeroed placeholder header before the records it wrote.
        expected = 8 + 4 * ntrees + ntotgals * galdesc.itemsize
        if size != expected:
            raise PartitionReadError(
                f"{fname}: {size} bytes, but its header ({ntrees} trees, {ntotgals} galaxies) "
                f"needs {expected}; the run may have been interrupted"
            )
        partitions.append((fname, ntrees, ntotgals))
        tot_ntrees += ntrees
        tot_ngals += ntotgals

    good_files = len(partitions)

    print(f"Input files contain: {tot_ntrees} trees, {tot_ngals} galaxies.")

    # Check if we found any galaxies
    if tot_ngals == 0:
        error_msg = "No galaxies found in the model files"
        if verbose:
            error(f"{error_msg}. Please check that the model files exist and are not empty.")
        raise FileNotFoundError(error_msg)

    galaxies = np.empty(tot_ngals, dtype=galdesc)

    offset = 0
    file_iterator = tqdm(partitions, desc="Reading galaxies") if verbose else partitions
    for fname, ntrees, ntotgals in file_iterator:
        if verbose:
            print(f"Reading {ntotgals} galaxies from file: {fname}")

        try:
            with open(fname, "rb") as fin:
                fin.seek(8 + 4 * ntrees)  # past the header and the galaxies-per-tree table
                records = _read_whole(fin, galdesc, ntotgals, fname, "galaxy records")
        except OSError as e:
            raise PartitionReadError(f"Error reading file {fname}: {e}") from e
        galaxies[offset : offset + ntotgals] = records
        offset += ntotgals

    galaxies = galaxies.view(np.recarray)

    volume_files = last_file - first_file + 1 if enumerated_output else good_files
    volume = scale_volume_by_file_fraction(box_size, params, volume_files, verbose)
    schema_units = units_from_schema(load_schema(dir_path))
    metadata = build_metadata(
        hubble_h,
        box_size,
        volume,
        tot_ngals,
        volume_files,
        ntrees=tot_ntrees,
        schema_units=schema_units,
    )

    return galaxies, volume, metadata


def read_data_hdf5(
    model_path, first_file, last_file, params, verbose=False, quiet=False, fields=None
):
    """
    Read halo data from Mimic HDF5 output files.

    Args:
        model_path: Path to model files (base name, may include _z0.000 suffix from binary format)
        first_file: First file number to read
        last_file: Last file number to read
        params: Dictionary with Mimic parameters
        verbose: Enable verbose output
        quiet: Suppress all output
        fields: Galaxy fields to read, or None (default) for the full record

    Returns:
        Tuple containing:
            - Numpy recarray of galaxy data
            - Volume of the simulation
            - Dictionary of metadata
    """
    if verbose:
        print(f"Reading galaxy data from HDF5 files: {model_path}")

    hubble_h = params["Hubble_h"]
    box_size = params["BoxSize"]

    dir_path = os.path.dirname(model_path)
    base_name = os.path.basename(model_path)

    # Extract redshift string (e.g. "_z1.386") from model_path to select snapshot.
    redshift_str = None
    if "_z" in base_name:
        parts = base_name.split("_z")
        redshift_str = f"_z{parts[1]}"
        base_name = parts[0]
        if verbose:
            print(f"Extracted redshift string: {redshift_str}, base name: {base_name}")

    from snapshot_redshift_mapper import SnapshotRedshiftMapper

    # param_file not available here; pass None.
    mapper_params = params.copy()
    mapper_params["quiet"] = quiet
    mapper_params["verbose"] = verbose
    mapper = SnapshotRedshiftMapper(None, mapper_params, dir_path)

    snapshot_num = None
    if redshift_str:
        # Find matching snapshot in mapper's redshift_strs
        try:
            idx = mapper.redshift_strs.index(redshift_str)
            snapshot_num = mapper.snapshots[idx]
            if verbose:
                print(f"Mapped {redshift_str} to snapshot {snapshot_num}")
        except ValueError:
            print(f"Error: Redshift string {redshift_str} not found in snapshot mapping")
            print(f"Available redshift strings: {mapper.redshift_strs[:10]}...")
            sys.exit(1)
    else:
        # No redshift suffix in model_path; use first OutputSnapshot.
        output_snapshots = params.get("OutputSnapshots", [])
        if output_snapshots:
            snapshot_num = output_snapshots[0]
            if verbose:
                print(f"No redshift in path, using first OutputSnapshot: {snapshot_num}")
        else:
            print("Error: No redshift in model path and no OutputSnapshots in parameter file")
            sys.exit(1)

    if verbose:
        print(f"Reading snapshot {snapshot_num}")

    master_file = os.path.join(dir_path, f"{base_name}.hdf5")

    galaxies_list = []
    tot_ngals = 0
    good_files = 0

    if os.path.exists(master_file):
        if verbose:
            print(f"Found master file: {master_file}")
        halos = hdf5_reader.read_hdf5_snapshot(master_file, snapshot_num, fields)
        if halos is not None:
            tot_ngals = len(halos)
            galaxies_list.append(halos)
            good_files = last_file - first_file + 1  # All files represented in master
            if verbose:
                print(f"Read {tot_ngals} halos from master file")
    else:
        # Fall back to individual partition files (no master file present).
        # Output partitions are numbered by output id, which differs by reader:
        # PARTITION_PER_FILE (L-Halo) numbers them by input file, while
        # PARTITION_ENUMERATED (Consistent-Trees) numbers them by global chunk id.
        # Enumerate whatever model_*.hdf5 partitions actually exist rather than
        # assuming the input file range maps to output file numbers.
        if verbose:
            print(f"Master file not found, reading individual partition files...")

        partition_files = _discover_hdf5_partition_files(dir_path, base_name)

        file_iterator = (
            tqdm(partition_files, desc="Reading HDF5 files") if verbose else partition_files
        )

        for fname in file_iterator:
            halos = hdf5_reader.read_hdf5_snapshot(fname, snapshot_num, fields)
            if halos is not None:
                galaxies_list.append(halos)
                tot_ngals += len(halos)
                if verbose:
                    print(f"Read {len(halos)} halos from {fname}")

        # The processed volume fraction depends on the input files actually read
        # (first_file..last_file), not the number of output partitions. Match the
        # master-file path's convention.
        good_files = last_file - first_file + 1

    if not galaxies_list:
        error_msg = "No halos found in HDF5 files"
        if verbose:
            error(f"{error_msg}. Please check that the HDF5 files exist and contain data.")
        raise FileNotFoundError(error_msg)

    galaxies = np.concatenate(galaxies_list)
    galaxies = galaxies.view(np.recarray)

    if verbose:
        print(f"Total halos read: {tot_ngals}")

    # ntrees defaults to 0 — not tracked in HDF5 format.
    volume = scale_volume_by_file_fraction(box_size, params, good_files, verbose)
    schema_units = units_from_schema(load_schema(dir_path))
    metadata = build_metadata(
        hubble_h, box_size, volume, tot_ngals, good_files, schema_units=schema_units
    )

    return galaxies, volume, metadata


def parse_arguments():
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(description="Mimic Plotting Tool")
    parser.add_argument("--param-file", required=True, help="Mimic parameter file (required)")
    parser.add_argument(
        "--first-file", type=int, help="First file to read (overrides parameter file)"
    )
    parser.add_argument(
        "--last-file", type=int, help="Last file to read (overrides parameter file)"
    )
    parser.add_argument(
        "--snapshot", type=int, help="Process only this snapshot number (overrides parameter file)"
    )
    parser.add_argument(
        "--all-snapshots", action="store_true", help="Process all available snapshots"
    )
    parser.add_argument(
        "--evolution-plots", action="store_true", help="Generate evolution plots only"
    )
    parser.add_argument(
        "--snapshot-plots", action="store_true", help="Generate snapshot plots only"
    )
    parser.add_argument(
        "--output-dir",
        help="Output directory for plots (default: <OutputDir>/plots)",
    )
    parser.add_argument("--format", default=".png", help="Output format (.png, .pdf)")
    parser.add_argument(
        "--plots", help="Comma-separated list of plots to generate (default: all available plots)"
    )
    parser.add_argument(
        "--exclude",
        help="Comma-separated list of plots to leave out (applied after --plots)",
    )
    parser.add_argument(
        "--use-tex",
        action="store_true",
        help="Use LaTeX for text rendering (not recommended)",
    )
    parser.add_argument("--verbose", "-v", action="store_true", help="Show detailed output")
    parser.add_argument("--quiet", "-q", action="store_true", help="Show minimal output")

    # >>> SAGE-NATIVE-HDF5 (isolated add-on) >>>
    parser.add_argument(
        "--input-format",
        choices=["mimic", "sage-hdf5"],
        default="mimic",
        help="Input data format. 'mimic' (default) reads Mimic binary or "
        "HDF5 output. 'sage-hdf5' reads native sage-model HDF5 output "
        "from the OutputDir set in the parameter file, applying the "
        "SAGE-to-Mimic field mapping so the same plotting code works "
        "on both.",
    )
    # <<< SAGE-NATIVE-HDF5 <<<

    args = parser.parse_args()

    # Quiet and verbose are mutually exclusive
    if args.quiet and args.verbose:
        parser.error("--quiet and --verbose cannot be used together")

    # Default to both snapshot and evolution plots if neither is specified
    if not args.evolution_plots and not args.snapshot_plots:
        args.snapshot_plots = True
        args.evolution_plots = True

    # Default to all plots if not specified
    if args.plots is None:
        args.plots = "all"

    return args


def get_available_plot_modules(plot_type, verbose=False):
    """
    Get available plot modules of a specific type.

    Args:
        plot_type: 'snapshot' or 'evolution'
        verbose: Enable verbose output

    Returns:
        Dictionary mapping plot names to their modules
    """
    modules = {}

    # Get the module patterns from the figures module
    if plot_type == "snapshot":
        module_patterns = SNAPSHOT_PLOTS
    else:  # 'evolution'
        module_patterns = EVOLUTION_PLOTS

    profile_plots = PROFILE_PLOTS.get(plot_type)
    if profile_plots is not None:
        known = set(module_patterns)
        missing = [name for name in profile_plots if name not in known]
        if missing and verbose:
            print(
                f"Warning: Plot profile references unknown {plot_type} plot(s): {', '.join(missing)}"
            )
        module_patterns = [name for name in profile_plots if name in known]

    # Import modules
    for pattern in module_patterns:
        try:
            module_name = f"figures.{pattern}"
            module = importlib.import_module(module_name)
            # Get the main plotting function from the module
            plot_func = getattr(module, "plot", None)
            if plot_func:
                modules[pattern] = plot_func
        except (ImportError, AttributeError) as e:
            if verbose:
                print(f"Warning: Could not import {module_name}: {e}")

    return modules


def load_and_validate_config(args):
    """Parse the run file, validate required parameters, and load the model figure package.

    Returns the populated MimicParameters; exits on any fatal configuration error.
    """
    try:
        params = MimicParameters(args.param_file)

        # >>> SAGE-NATIVE-HDF5 (isolated add-on) >>>
        # Stash the input-format choice so read_data() can dispatch to the
        # SAGE-native reader without changing its function signature.
        params.params["_input_format"] = args.input_format
        if args.input_format == "sage-hdf5":
            # SAGE .par files use different key names for two params Mimic expects.
            if "FileNameGalaxies" in params.params and "OutputFileBaseName" not in params.params:
                params.params["OutputFileBaseName"] = params.params["FileNameGalaxies"]
            if "LastSnapShotNr" in params.params and "LastSnapshotNr" not in params.params:
                params.params["LastSnapshotNr"] = params.params["LastSnapShotNr"]
            if not args.quiet:
                print("Input format    : sage-hdf5 (native sage-model HDF5)")
        # <<< SAGE-NATIVE-HDF5 <<<

        # Show a concise summary unless in quiet mode
        if not args.quiet:
            summary_keys = [
                "OutputDir",
                "OutputFileBaseName",
                "FirstFile",
                "LastFile",
                "BoxSize",
                "Hubble_h",
            ]
            print("Parameter file summary:")
            for key in summary_keys:
                if key in params.params:
                    print(f"  {key:16s} = {params.params[key]}")

        # Extra detail only in verbose mode
        if args.verbose:
            print(f"\nLoaded parameters from {args.param_file}")
            print("Raw parameter values:")
            for key, value in params.params.items():
                print(f"  {key} = {value} (type: {type(value)})")
    except Exception as e:
        error(f"Could not load parameter file: {e}")
        sys.exit(1)

    required_params = [
        "OutputDir",
        "OutputFileBaseName",
        "FirstFile",
        "LastFile",
        "BoxSize",
        "Hubble_h",
        "FileWithSnapList",
    ]
    if validate_required_params(params.params, required_params):
        sys.exit(1)

    try:
        configure_figure_package(params.params, args.param_file, args.verbose)
        configure_plot_profile(params.params, args.param_file, args.verbose)
    except Exception as e:
        error(f"Could not load model plotting package: {e}")
        sys.exit(1)

    return params


def resolve_paths(params, args):
    """Resolve and validate run paths; return the plots output directory.

    Updates params in place with absolute OutputDir/SimulationDir/FileWithSnapList and
    sets up matplotlib. Exits if the output directory or snapshot list is missing or
    unwritable.
    """
    output_dir = resolve_run_path(params["OutputDir"])
    params.params["OutputDir"] = output_dir

    simulation_dir = params.get("SimulationDir")
    if simulation_dir:
        simulation_dir = resolve_relative_path(simulation_dir, args.param_file)
        params.params["SimulationDir"] = simulation_dir

    file_name_base = params["OutputFileBaseName"]
    file_with_snap_list = resolve_relative_path(params["FileWithSnapList"], args.param_file)
    params.params["FileWithSnapList"] = file_with_snap_list

    if args.verbose:
        print(f"Parameter file details:")
        print(f"  OutputDir: {output_dir}")
        print(f"  SimulationDir: {simulation_dir if simulation_dir else 'Not specified'}")
        print(f"  OutputFileBaseName: {file_name_base}")
        print(f"  FirstFile: {params['FirstFile']}")
        print(f"  LastFile: {params['LastFile']}")
        print(f"  FileWithSnapList: {file_with_snap_list}")
        print(f"  BoxSize: {params['BoxSize']}")
        print(f"  Hubble_h: {params['Hubble_h']}")

    if not os.path.exists(output_dir):
        error(f"OutputDir '{output_dir}' specified in parameter file does not exist.")
        sys.exit(1)
    if not os.access(output_dir, os.W_OK):
        error(f"OutputDir '{output_dir}' specified in parameter file is not writable.")
        sys.exit(1)
    if not os.path.exists(file_with_snap_list):
        error(
            f"FileWithSnapList '{file_with_snap_list}' not found. "
            "Please verify the path is correct in the parameter file."
        )
        sys.exit(1)

    setup_matplotlib(args.use_tex)

    # Set the plots directory independently from the model output directory.
    if args.output_dir:
        plots_dir = resolve_relative_path(args.output_dir, args.param_file)
    else:
        plots_dir = os.path.join(output_dir, "plots")

    if args.verbose:
        print(f"  Using output directory: '{plots_dir}'")

    try:
        os.makedirs(plots_dir, exist_ok=True)
        if args.verbose:
            print(f"  Successfully created/verified output directory: {plots_dir}")
    except Exception as e:
        error(f"Could not create output directory {plots_dir}: {e}")
        sys.exit(1)

    return plots_dir


def resolve_file_range(params, args):
    """Return (first_file, last_file), honouring CLI overrides and validating the range."""
    if args.first_file is not None:
        first_file = args.first_file
        if args.verbose:
            print(f"Using first_file={first_file} from command-line argument")
    else:
        first_file = params["FirstFile"]
        if args.verbose:
            print(f"Using first_file={first_file} from parameter file")

    if args.last_file is not None:
        last_file = args.last_file
        if args.verbose:
            print(f"Using last_file={last_file} from command-line argument")
    else:
        last_file = params["LastFile"]
        if args.verbose:
            print(f"Using last_file={last_file} from parameter file")

    if first_file > last_file:
        error(f"FirstFile ({first_file}) is greater than LastFile ({last_file})")
        sys.exit(1)

    return first_file, last_file


def parse_plot_names(text):
    """Split a comma-separated plot list, stripping whitespace and dropping empty entries."""
    return [name.strip() for name in text.split(",") if name.strip()]


def resolve_plot_selection(plots_arg, exclude_arg):
    """Resolve --plots and --exclude against the active model's figure registry.

    ``--plots`` picks the candidate set (``"all"`` means every registered figure) and
    ``--exclude`` removes names from it. Every named plot must be registered in the model's
    ``SNAPSHOT_PLOTS`` or ``EVOLUTION_PLOTS`` (the model's full figure inventory; the active
    profile then decides which selected figures run); an unknown name or an explicitly empty
    ``--plots`` is fatal.

    Returns ``(selected_plots, excluded_plots)``. ``selected_plots`` is None when nothing
    restricts the run (every plot in the profile runs), otherwise the list of plots allowed to
    run, which may be empty. ``excluded_plots`` is the de-duplicated ``--exclude`` list.
    """
    registry = list(dict.fromkeys(SNAPSHOT_PLOTS + EVOLUTION_PLOTS))
    chosen = None if plots_arg == "all" else parse_plot_names(plots_arg)
    if chosen == []:
        error(f"--plots names no plots. Valid plots: {', '.join(registry)}")
        sys.exit(1)
    excluded = list(dict.fromkeys(parse_plot_names(exclude_arg or "")))

    for flag, names in (("--plots", chosen or []), ("--exclude", excluded)):
        unknown = [name for name in names if name not in registry]
        if unknown:
            error(
                f"Unknown plot name(s) in {flag}: {', '.join(unknown)}. "
                f"Valid plots: {', '.join(registry)}"
            )
            sys.exit(1)

    if not excluded:
        return chosen, []
    candidates = registry if chosen is None else chosen
    return [name for name in candidates if name not in excluded], excluded


def run_plot_modules(plot_modules, selected_plots, gate_galaxies, call_kwargs, skip_label, args):
    """Filter and run a set of plot modules, returning (created_paths, skipped_validation).

    Plots are filtered to ``selected_plots`` (when not None; an empty list selects nothing) and
    then to those whose declared PLOT_REQUIREMENTS are satisfied by ``gate_galaxies``;
    unsatisfied plots are reported as a "missing properties" skip. Each remaining plot is called
    with ``call_kwargs`` and its ``(path, skip_msg)`` return is recorded.
    """
    if selected_plots is not None:
        plot_modules = {k: v for k, v in plot_modules.items() if k in selected_plots}

    available_plots = {}
    skipped_props = {}
    for plot_name, plot_func in plot_modules.items():
        required_props = PLOT_REQUIREMENTS.get(plot_name, [])
        if required_props and gate_galaxies is not None:
            props_available, missing_props = check_required_properties(
                gate_galaxies, required_props
            )
            if not props_available:
                skipped_props[plot_name] = missing_props
                continue
        available_plots[plot_name] = plot_func

    if skipped_props:
        print(f"\nSkipping {len(skipped_props)} {skip_label} due to missing properties:")
        for plot_name, missing in skipped_props.items():
            print(f"  - {plot_name}: missing {', '.join(missing)}")
        print(f"  (Enable physics modules to generate these plots)\n")

    created = []
    skipped_validation = {}
    for plot_name, plot_func in available_plots.items():
        try:
            if args.verbose:
                print(f"Generating {plot_name}...")
            plot_path, skip_msg = plot_func(**call_kwargs)
            if plot_path:
                created.append(plot_path)
                if not args.quiet:
                    print(f"Created {plot_name} plot")
            elif skip_msg:
                skipped_validation[plot_name] = skip_msg
                if args.verbose:
                    print(f"Skipped {plot_name}: {skip_msg}")
        except Exception as e:
            FAILED_PLOTS[plot_name] = f"{type(e).__name__}: {e}"
            print(f"Error generating {plot_name}: {FAILED_PLOTS[plot_name]}", file=sys.stderr)

    return created, skipped_validation


def generate_snapshot_plots(params, args, output_dir, selected_plots):
    """Read the requested snapshot and generate its plots.

    Returns at once, reading nothing, when no registered snapshot figure is selected.

    Returns (created_paths, skipped_validation, data_available).
    """
    if not args.quiet:
        print_phase("SNAPSHOT PLOTS")

    plot_modules = get_available_plot_modules("snapshot", args.verbose)
    if args.verbose:
        print(f"Available snapshot plots: {', '.join(plot_modules.keys())}")
    if selected_plots is not None:
        plot_modules = {k: v for k, v in plot_modules.items() if k in selected_plots}
    if not plot_modules:
        if not args.quiet:
            print("No snapshot plots are registered or selected; skipping the snapshot stage.")
        return [], {}, False

    model_path = params["OutputDir"]
    snapshot = args.snapshot if args.snapshot is not None else params.get("LastSnapshotNr")
    if snapshot is None:
        error(
            "Could not derive the last snapshot from FileWithSnapList "
            "and no snapshot was specified."
        )
        sys.exit(1)

    file_name_base = params["OutputFileBaseName"]
    if args.verbose:
        print(f"\nModel file discovery:")
        print(f"  model_path from params: '{model_path}'")
        print(f"  file_name_base: '{file_name_base}'")
        print(f"  Using snapshot: {snapshot}")

    # Map the snapshot to its redshift filename suffix.
    mapper_params = params.params.copy()
    mapper_params["quiet"] = args.quiet
    mapper_params["verbose"] = args.verbose
    mapper = SnapshotRedshiftMapper(args.param_file, mapper_params, model_path)
    redshift_str = mapper.get_redshift_str(snapshot)
    redshift = mapper.get_redshift(snapshot)
    if args.verbose:
        print(f"  Redshift string for snapshot {snapshot}: {redshift_str} (z={redshift:.4f})")

    base_model_file = os.path.join(model_path, f"{file_name_base}{redshift_str}")
    if args.verbose:
        print(f"  Using model file base: {base_model_file}")

    if validate_required_params(params.params, ["FirstFile", "LastFile"], "snapshot plots"):
        sys.exit(1)
    first_file, last_file = resolve_file_range(params, args)

    try:
        galaxies, volume, metadata = read_data(
            model_path=base_model_file,
            first_file=first_file,
            last_file=last_file,
            params=params.params,
            verbose=args.verbose,
            quiet=args.quiet,
        )
        metadata["redshift"] = redshift
        if args.verbose:
            print(f"Read {len(galaxies)} galaxies from volume {volume:.2f} (Mpc/h)³")
    # >>> SAGE-NATIVE-HDF5 (isolated add-on) >>>
    # A width mismatch is a refusal to report, not a missing-data condition to skip.
    except SageNativeWidthError as e:
        error(str(e))
        sys.exit(1)
    # <<< SAGE-NATIVE-HDF5 <<<
    except PartitionReadError as e:
        error(str(e))
        sys.exit(1)
    except Exception as e:
        if not args.quiet:
            if args.verbose:
                warn(f"Could not read snapshot data: {e}")
            warn("Skipping snapshot plots (no data available)")
        # If only snapshot plots were requested and they failed, exit with error.
        if not args.evolution_plots:
            error("No plots could be generated.")
            sys.exit(1)
        if not args.quiet:
            print("")
        return [], {}, False

    call_kwargs = dict(
        galaxies=galaxies,
        volume=volume,
        metadata=metadata,
        params=params.params,
        output_dir=output_dir,
        output_format=args.format,
        verbose=args.verbose,
    )
    created, skipped_validation = run_plot_modules(
        plot_modules, selected_plots, galaxies, call_kwargs, "plot(s)", args
    )
    if args.verbose:
        print(f"Generated {len(created)} snapshot plots.")
    return created, skipped_validation, True


def resolve_evolution_read_fields(plot_modules, selected_plots, evolution_plot_fields):
    """Resolve the galaxy field subset evolution plots need, or None for a full read.

    Args:
        plot_modules: Dict of plot name -> plot function for the active profile
        selected_plots: Optional set/list restricting which plots will run (--plots= and
            --exclude=), where None means every plot in plot_modules and an empty list none
        evolution_plot_fields: Dict of plot name -> required galaxy field names
            (e.g. the model's EVOLUTION_PLOT_FIELDS registry)

    Returns:
        Sorted list of field names to read, or None if the registry does not cover
        every candidate plot (the conservative fallback: read every field).
    """
    candidate_plots = [
        name for name in plot_modules if selected_plots is None or name in selected_plots
    ]
    if not candidate_plots or not all(name in evolution_plot_fields for name in candidate_plots):
        return None
    needed = set()
    for name in candidate_plots:
        needed.update(evolution_plot_fields[name])
    return sorted(needed)


def generate_evolution_plots(params, args, output_dir, selected_plots):
    """Read every evolution snapshot and generate the evolution plots.

    Returns at once, reading nothing, when no registered evolution figure is selected.

    Returns (created_paths, skipped_validation).
    """
    if not args.quiet:
        print_phase("EVOLUTION PLOTS")

    plot_modules = get_available_plot_modules("evolution", args.verbose)
    if args.verbose:
        print(f"Available evolution plots: {', '.join(plot_modules.keys())}")
    if selected_plots is not None:
        plot_modules = {k: v for k, v in plot_modules.items() if k in selected_plots}
    if not plot_modules:
        if not args.quiet:
            print("No evolution plots are registered or selected; skipping the evolution stage.")
        return [], {}

    mapper_params = params.params.copy()
    mapper_params["quiet"] = args.quiet
    mapper_params["verbose"] = args.verbose
    mapper = SnapshotRedshiftMapper(args.param_file, mapper_params, params["OutputDir"])
    if args.verbose:
        print(mapper.debug_info())

    # Determine which snapshots to process
    if args.all_snapshots:
        snapshots = mapper.get_all_snapshots()
        if args.verbose:
            print(f"Using all {len(snapshots)} available snapshots")
    elif args.snapshot is not None:
        if args.snapshot not in mapper.snapshots:
            error(f"Specified snapshot {args.snapshot} not found in redshift mapping")
            print(f"Available snapshots: {mapper.snapshots}")
            sys.exit(1)
        snapshots = [args.snapshot]
        if args.verbose:
            print(f"Using single snapshot: {args.snapshot}")
    else:
        # Use the evolution snapshots determined by the mapper (prioritises OutputSnapshots).
        snapshots = mapper.get_evolution_snapshots()
        if len(snapshots) < 2:
            error("At least 2 snapshots are required for evolution plots")
            print(f"Available snapshots: {snapshots}")
            sys.exit(1)
        redshifts = [mapper.get_redshift(snap) for snap in snapshots]
        if args.verbose:
            print(f"Using {len(snapshots)} snapshots for evolution plots")
            print(f"Redshift range: z={min(redshifts):.3f} to z={max(redshifts):.3f}")

    if args.verbose:
        print(f"Selected snapshots for evolution plots: {snapshots}")
        print(
            "Corresponding redshifts: "
            f"{[mapper.get_redshift(snap) if snap >= 0 else 0.0 for snap in snapshots]}"
        )

    # Every requested snapshot is held in memory at once (see snapshot_data below), so the
    # working set scales with the number of snapshots times the full galaxy record. Evolution
    # figures only read a few named fields, so resolve the union needed by the plots that will
    # actually run and let the HDF5 reader skip the rest of the record. Any gap in the model's
    # registry resolves to None (read everything, today's behaviour): under-reading a field a
    # figure needs would be a correctness bug, not just a slow plot.
    read_fields = resolve_evolution_read_fields(plot_modules, selected_plots, EVOLUTION_PLOT_FIELDS)
    if args.verbose:
        print(f"Galaxy fields to read: {', '.join(read_fields) if read_fields else 'all'}")

    # Read galaxy data for each snapshot
    snapshot_data = {}
    snapshot_iterator = (
        tqdm(snapshots, desc="Loading snapshot data for evolution plots")
        if args.verbose
        else snapshots
    )
    for snap in snapshot_iterator:
        redshift = mapper.get_redshift(snap)
        model_file_base = mapper.get_model_file_path(snap, 0).rsplit("_", 1)[
            0
        ]  # Remove file number
        if args.verbose:
            print(f"Processing snapshot {snap} (z={redshift:.3f})")
            print(f"Using model file pattern: {model_file_base}")

        if validate_required_params(
            params.params,
            ["FirstFile", "LastFile", "NumSimulationTreeFiles"],
            "evolution plots",
        ):
            sys.exit(1)
        first_file, last_file = resolve_file_range(params, args)

        try:
            galaxies, volume, metadata = read_data(
                model_path=model_file_base,
                first_file=first_file,
                last_file=last_file,
                params=params.params,
                verbose=args.verbose,
                quiet=args.quiet,
                fields=read_fields,
            )
            metadata["redshift"] = redshift
            snapshot_data[snap] = (galaxies, volume, metadata)
            if args.verbose:
                print(f"  Read {len(galaxies)} galaxies at z={redshift:.2f}")
        # >>> SAGE-NATIVE-HDF5 (isolated add-on) >>>
        # A width mismatch is a refusal to report, not a snapshot to skip.
        except SageNativeWidthError as e:
            error(str(e))
            sys.exit(1)
        # <<< SAGE-NATIVE-HDF5 <<<
        except PartitionReadError as e:
            error(str(e))
            sys.exit(1)
        except Exception as e:
            if args.verbose:
                warn(f"Could not read snapshot {snap}: {e}")
            # Continue to next snapshot - skipped snapshots won't be in the summary

    if not snapshot_data:
        if not args.quiet:
            warn("Skipping evolution plots (no data available)")
        return [], {}

    # Check properties in the first available snapshot as a representative sample.
    sample_galaxies = next(iter(snapshot_data.values()))[0]
    call_kwargs = dict(
        snapshots=snapshot_data,
        params=params.params,
        output_dir=output_dir,
        output_format=args.format,
        verbose=args.verbose,
    )
    created, skipped_validation = run_plot_modules(
        plot_modules, selected_plots, sample_galaxies, call_kwargs, "evolution plot(s)", args
    )
    if args.verbose:
        print(f"Generated {len(created)} evolution plots.")
    return created, skipped_validation


def print_run_summary(
    args,
    output_dir,
    snapshot_created,
    snapshot_skipped,
    evolution_created,
    evolution_skipped,
    excluded_plots=(),
):
    """Print the optional SKIPPED PLOTS detail and the final COMPLETE summary.

    ``excluded_plots`` (the --exclude names) is reported on its own line, apart from skipped.
    """
    total_skipped = 0
    if args.snapshot_plots:
        total_skipped += len(snapshot_skipped)
    if args.evolution_plots:
        total_skipped += len(evolution_skipped)

    if args.verbose and total_skipped > 0:
        print_phase("SKIPPED PLOTS")
        print(f"Skipped {total_skipped} plot(s) due to insufficient data")
        print()
        if args.snapshot_plots and snapshot_skipped:
            print("Snapshot plots:")
            for plot_name, reason in snapshot_skipped.items():
                print(f"  • {plot_name}")
                print(f"    {reason}")
            print()
        if args.evolution_plots and evolution_skipped:
            print("Evolution plots:")
            for plot_name, reason in evolution_skipped.items():
                print(f"  • {plot_name}")
                print(f"    {reason}")
            print()

    if args.quiet:
        print("... finished\n")
    if not args.quiet:
        print_phase("COMPLETE")

    total_plots = 0
    if args.snapshot_plots:
        print(f"Snapshot plots  : {len(snapshot_created)}")
        total_plots += len(snapshot_created)
    if args.evolution_plots:
        print(f"Evolution plots : {len(evolution_created)}")
        total_plots += len(evolution_created)

    print(f"Plots created   : {total_plots}")
    print(f"Skipped plots   : {total_skipped} (run with --verbose flag for details)")
    if FAILED_PLOTS:
        print(f"Failed plots    : {len(FAILED_PLOTS)} ({', '.join(FAILED_PLOTS)})")
    if excluded_plots:
        print(f"Excluded plots  : {len(excluded_plots)} ({', '.join(excluded_plots)})")
    print(f"Output location : {output_dir}")


def main():
    """Main execution function."""
    args = parse_arguments()

    # Startup banner
    print_banner(args.param_file, quiet=args.quiet)

    # Parse, validate, and load the active model's figure package and plot profile.
    if not args.quiet:
        print_phase("CONFIGURATION")
    params = load_and_validate_config(args)

    # Determine which plots to generate (fails early on an unknown plot name).
    selected_plots, excluded_plots = resolve_plot_selection(args.plots, args.exclude)
    output_dir = resolve_paths(params, args)

    # Show simple progress message in quiet mode
    if args.quiet:
        print("\nCreating plots ...")

    snapshot_created, snapshot_skipped = [], {}
    evolution_created, evolution_skipped = [], {}

    # Generate snapshot plots
    if args.snapshot_plots:
        snapshot_created, snapshot_skipped, _ = generate_snapshot_plots(
            params, args, output_dir, selected_plots
        )

    # Generate evolution plots
    if args.evolution_plots:
        evolution_created, evolution_skipped = generate_evolution_plots(
            params, args, output_dir, selected_plots
        )

    print_run_summary(
        args,
        output_dir,
        snapshot_created,
        snapshot_skipped,
        evolution_created,
        evolution_skipped,
        excluded_plots,
    )
    if FAILED_PLOTS:
        sys.exit(1)


if __name__ == "__main__":
    main()
