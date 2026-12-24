"""Fixtures shared by several test modules.

Each is the one definition its users import: fake Mimic roots and stores, spec and fit builders,
emulator and region directories, and the case classes built on them.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import contextlib  # noqa: E402
import hashlib  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import unittest  # noqa: E402
from pathlib import Path  # noqa: E402
from types import SimpleNamespace  # noqa: E402
from unittest import mock  # noqa: E402

import h5py  # noqa: E402
import mimic_bench.cli as cli  # noqa: E402
import mimic_bench.region as region_module  # noqa: E402
import mimic_bench.store_inputs as store_inputs_module  # noqa: E402
import mimic_bench.validation as validation  # noqa: E402
import numpy as np  # noqa: E402
import yaml  # noqa: E402
from common import (  # noqa: E402
    FAKE_MIMIC_MODE,
    FAKE_MIMIC_RUNS,
    REPO_ROOT,
    fake_calibration_mimic_script,
    fake_mimic_root,
    in_process_mimic,
    process_tmp_path,
    run_named_set,
    save_fixture_emulator,
    summary_counts,
    tmp_path,
    write_proposed_design,
    write_store_design,
    write_store_run,
)
from mimic_bench.calibration_spec import load_calibration_spec  # noqa: E402
from mimic_bench.component_contracts import ObservedColumn, TargetColumn  # noqa: E402
from mimic_bench.design import sobol_design  # noqa: E402
from mimic_bench.fit_definition import (  # noqa: E402
    FitDefinition,
    FitDefinitionError,
    FitStatistic,
    load_check_definition,
    load_fit_definition,
)
from mimic_bench.multi_emulator import (  # noqa: E402
    EMULATORS,
    MultiEmulator,
    Prediction,
    emulate_command,
)
from mimic_bench.posterior import Draws, sampled_parameters, summarise  # noqa: E402
from mimic_bench.provenance import sha256_bytes  # noqa: E402
from mimic_bench.reduction import reducer_set_identity  # noqa: E402
from mimic_bench.region import REGION_JSON, REGIONS  # noqa: E402
from mimic_bench.runfile import dump_calibration_run_file, parse_template  # noqa: E402
from mimic_bench.statistics import (  # noqa: E402
    HELPER_DIRECTORY,
    HELPER_MODULES,
)
from mimic_bench.store import plan_runs  # noqa: E402
from mimic_bench.training import (  # noqa: E402
    TrainingData,
    Unsupported,
    column_id,
    input_names,
    training_data,
)

TABLE_LINEAR = {"kind": "table_linear", "column": "sigma_phi"}


FRACTION_FILE = "bench/mimic-bench/specs/extensions/selection_fraction.py"
"""The outside kind's file, relative to the repository root (and to every fixture root)."""


def fraction_statistic(**changes) -> dict:
    """A ``selection_fraction`` statistic, per snapshot, of the galaxies whose Type (schema label
    ``none``) is above 0.5."""
    entry = {
        "name": "frac",
        "kind": "selection_fraction",
        "satisfy": [{"property": "Type", "above": 0.5}],
        "snapshots": [4, 3],
    }
    entry.update(changes)
    return entry


TEMPLATE = """\
model:
  name: fixmodel
simulation:
  name: fixsim
modules:
  parameters:
    Alpha: 0.05
    Beta: 3.0
    Gamma: 0.0
    Mode: 2
    Label: some text
"""
"""The fixture run-file template: three ranged parameters and two switches."""

RANGES = """\
parameters:
  - name: Alpha
    description: An efficiency
    range: [0.01, 0.25]
    scale: log
    searched: true
    reason: searched in the fixture
  - name: Beta
    description: A factor held fixed
    range: [0.6, 10.0]
    scale: log
    searched: false
    reason: held in the fixture
  - name: Gamma
    description: A fraction
    range: [0.0, 0.6]
    scale: linear
    searched: true
    reason: searched in the fixture
"""
"""The fixture package's parameter ranges: Alpha and Gamma searched."""

SIMULATION_INFO = """\
input:
  first_file: 0
  last_file: 7
  tree_name: trees_063
  tree_type: lhalo_binary
  simulation_dir: simulations/fixsim/snapshots
  snapshot_list_file: simulations/fixsim/fixsim.a_list
simulation:
  cosmology:
    omega_matter: 0.25
    omega_lambda: 0.75
    hubble_h: 0.73
  box_size:
    value: 62.5
    units: Mpc/h
    h_convention: carried
"""
"""The fixture simulation: eight tree files of a 62.5 Mpc/h box at h = 0.73."""

A_LIST = "0.25\n0.4\n0.5\n0.8\n1.0\n"
"""Snapshots 0-4 at z = 1/a - 1 = 3, 1.5, 1, 0.25 and 0."""


def sidecar(columns: list[tuple[str, str, object, object]], table_h: object = 1) -> str:
    """A sidecar in the observations schema; each column is ``(name, kind, h_power, log)``."""
    lines = [
        "quantity: a fixture",
        "paper: none",
        "source: the test",
        "redshift: not stated",
        "columns:",
    ]
    for name, kind, h_power, log in columns:
        lines.append(
            f"  - {{name: {name}, kind: {kind}, units: none, h_power: {h_power}, log: {log}}}"
        )
    lines += [f"table_h: {table_h}", "imf: not stated", "errors: not stated"]
    lines.append('checked: "not checked: a fixture"')
    return "\n".join(lines) + "\n"


MF_COLUMNS = [("log10_mass", "number", -2, "true"), ("phi", "number", 3, "false")]
MF_COLUMNS.append(("sigma_phi", "number", 3, "false"))
MF_ROWS = "log10_mass,phi,sigma_phi\n9.05,0.02,0.002\n9.15,0.01,0.001\n9.25,0.005,0.0005\n"
MF_NOT_STATED = [(name, kind, "not stated", log) for name, kind, _, log in MF_COLUMNS]

TABLES = {
    # A mass function with numeric sidecar h powers, as Baldry's: centres 9.05, 9.15, 9.25.
    "fixmf": (sidecar(MF_COLUMNS), MF_ROWS),
    # The same values with every h power "not stated", so only a witness can catch an h slip.
    "fixmf_ns": (sidecar(MF_NOT_STATED), MF_ROWS),
    # Two samples labelled by z_low, rows in descending mass, unevenly spaced (0.098, 0.099 dex).
    "fixmulti": (
        sidecar(
            [
                ("z_low", "number", 0, "false"),
                ("log10_mass", "number", "not stated", "not stated"),
                ("log10_phi", "number", "not stated", "true"),
            ],
            table_h=0.7,
        ),
        "z_low,log10_mass,log10_phi\n1.0,10.197,-3.0\n1.0,10.098,-2.8\n1.0,10.0,-2.6\n"
        "2.0,11.0,-4.0\n2.0,10.9,-3.8\n",
    ),
    # A density by redshift row, as Driver's.
    "fixdensity": (
        sidecar(
            [
                ("z_min", "number", 0, "false"),
                ("z_max", "number", 0, "false"),
                ("log10_sfrd", "number", "not stated", "true"),
            ],
            table_h=0.7,
        ),
        "z_min,z_max,log10_sfrd\n0.02,0.08,-1.9\n0.2,0.3,-1.8\n0.9,1.1,-1.3\n1.4,1.6,-1.2\n",
    ),
    # Individual galaxies for a binned median.
    "fixmedian": (
        sidecar(
            [
                ("log10_msph", "number", "not stated", "true"),
                ("log10_mbh", "number", "not stated", "true"),
            ],
            table_h="not stated",
        ),
        "log10_msph,log10_mbh\n9.5,6.5\n10.5,7.5\n",
    ),
}
"""The fixture observation tables: stem -> (sidecar, CSV)."""

# Witness values of fixmf row 1, worked out here rather than by the conversion functions:
# log10 M + h_power x log10(h / table_h) + imf_shift = 9.15 - 2 log10(0.73) - 0.26, and
# phi x (h / table_h)^3 = 0.01 x 0.73^3 = 0.00389017, sigma 0.001 x 0.73^3 = 0.000389017.
WITNESS_MASS = 9.15 - 2.0 * math.log10(0.73) - 0.26
WITNESS_PHI = 0.01 * 0.389017
WITNESS_SIGMA = 0.001 * 0.389017


def none_conversion(note: str = "not converted in the fixture", scale: str | None = None) -> dict:
    """A ``none`` conversion with its note, and its ``scale`` when given (a value or error column
    needs one; the coordinate ``x`` takes none)."""
    conversion = {"function": "none", "note": note}
    if scale is not None:
        conversion["scale"] = scale
    return conversion


def good_spec() -> dict:
    """The known-good fixture spec, as the mapping its YAML holds."""
    return {
        "model": "fixmodel",
        "simulation": "fixsim",
        "template": "models/fixmodel/input/run.yaml",
        "box": {"first_file": 0, "last_file": 3},
        "substeps": {"range": [10, 50], "scale": "log"},
        "parameters": {
            "from_metadata": True,
            "overrides": [{"name": "Alpha", "range": [0.02, 0.2]}],
        },
        "inert_control": {"name": "Inert", "range": [0.1, 10], "scale": "log"},
        "switches": {"Mode": 2, "Label": "some text"},
        "statistics": [
            {
                "name": "mf",
                "kind": "mass_function",
                "property": "MassField",
                "snapshots": [4],
                "bins": {"edges": [9.0, 9.1, 9.2, 9.3]},
                "target": {
                    "table": "fixmf",
                    "x": "log10_mass",
                    "y": "phi",
                    "err": "sigma_phi",
                    "comparison_window": [0.0, 0.2],
                    "conversion": {
                        "x": {
                            "function": "convert_log_mass",
                            "h_power": -2,
                            "table_h": 1,
                            "imf_shift_dex": -0.26,
                        },
                        "y": {"function": "convert_density", "h_power": 3},
                        "err": {"function": "convert_density", "h_power": 3, "table_h": 1},
                    },
                    "witnesses": [
                        {"row": 1, "column": "log10_mass", "expected": WITNESS_MASS},
                        {"row": 1, "column": "phi", "expected": WITNESS_PHI},
                        {"row": 1, "column": "sigma_phi", "expected": WITNESS_SIGMA},
                    ],
                },
            },
            {
                "name": "multi",
                "kind": "mass_function",
                "property": "MassField",
                "snapshots": [2],
                # Centres 10.0, 10.098, 10.197 (sorted): mirrored ends 10.0 - 0.049 and
                # 10.197 + 0.0495, midpoints 10.049 and 10.1475.
                "bins": {"edges": [9.951, 10.049, 10.1475, 10.2465]},
                "target": {
                    "table": "fixmulti",
                    "label_column": "z_low",
                    "label": 1.0,
                    "x": "log10_mass",
                    "y": "log10_phi",
                    "comparison_window": [0.9, 1.1],
                    "conversion": {"x": none_conversion(), "y": none_conversion(scale="log10")},
                },
            },
            {
                "name": "median",
                "kind": "binned_median",
                "x_property": "XField",
                "y_property": "YField",
                "snapshots": [4],
                "bins": {"edges": [9.0, 10.0, 11.0]},
                "min_count": 2,
                "target": {
                    "table": "fixmedian",
                    "x": "log10_msph",
                    "y": "log10_mbh",
                    "comparison_window": [0.0, 0.1],
                    "conversion": {"x": none_conversion(), "y": none_conversion(scale="log10")},
                },
            },
            {
                "name": "dens",
                "kind": "density",
                "property": "RateField",
                "snapshots": [4, 3, 2],
                "target": {
                    "table": "fixdensity",
                    "y": "log10_sfrd",
                    "comparison_window": [0.0, 2.0],
                    "matches": [
                        {"snapshot": 4, "rows": [0], "window": [0.0, 0.08]},
                        {"snapshot": 3, "rows": [1]},
                        {"snapshot": 2, "rows": [2]},
                    ],
                    "conversion": {"y": none_conversion("h power not stated", "log10")},
                },
            },
        ],
        "design": {"seed": 7, "sets": [{"name": "a", "size": 4}, {"name": "b", "size": 2}]},
        "store": "store",
    }


def write_fixture_repository(root: Path) -> None:
    """Write the fixture model package, simulation and observation tables under ``root``."""
    package = root / "models" / "fixmodel"
    (package / "input").mkdir(parents=True)
    (package / "input" / "run.yaml").write_text(TEMPLATE)
    (package / "parameter_ranges.yaml").write_text(RANGES)
    simulation = root / "simulations" / "fixsim"
    simulation.mkdir(parents=True)
    (simulation / "simulation_info.yaml").write_text(SIMULATION_INFO)
    (simulation / "fixsim.a_list").write_text(A_LIST)
    observations = root / "observations"
    observations.mkdir()
    for stem, (meta, rows) in TABLES.items():
        (observations / f"{stem}.yaml").write_text(meta)
        (observations / f"{stem}.csv").write_text(rows)


H = 0.73
"""The fixture simulation's hubble_h."""


VOLUME_H = 62.5**3 * 4 / 8
"""Files 0-3 of 8 of a 62.5 Mpc/h box: 244140.625 x 4 / 8 = 122070.3125 (Mpc/h)^3."""

VOLUME_PHYS = VOLUME_H / 0.389017
"""The same volume h-free: over 0.73^3 = 0.389017, in comoving Mpc^3."""

UNITS = {
    "Type": "none",
    "MassField": "1e10 Msun/h",
    "XField": "1e10 Msun/h",
    "YField": "1e10 Msun",
    "RateField": "Msun/yr",
}
"""The synthetic schema's unit labels: masses with and without h, and a rate."""

RUN = {
    "ModelName": "fixmodel",
    "SimulationName": "fixsim",
    "FirstFile": np.int32(0),
    "LastFile": np.int32(3),
    "BoxSize": 62.5,
    "Hubble_h": H,
}
"""The synthetic run's RunProperties, agreeing with the fixture spec."""

DTYPE = [
    ("Type", "i4"),
    ("MassField", "f4"),
    ("XField", "f4"),
    ("YField", "f4"),
    ("RateField", "f4"),
]
"""The synthetic galaxies' fields, single precision as Mimic writes masses."""

# Snapshot 4: per galaxy, its type, log10 h-free Msun of MassField, XField and YField (None for
# a zero), and RateField in Msun/yr.
SNAP4 = [
    (0, 9.05, 9.2, 6.0, 1.0),
    (1, 9.105, 9.5, 6.5, 2.0),
    (2, 9.15, 9.7, 7.0, 0.0),
    (0, 9.25, 9.4, None, 3.0),
    (0, None, None, 7.0, 0.5),
    (1, 8.5, 10.5, 7.5, 0.5),
]
SNAP3 = [(0, None, None, None, 4.0), (1, None, None, None, 0.0)]
SNAP2 = [
    (0, 10.0, None, None, 0.25),
    (1, 10.1, None, None, 0.25),
    (2, 10.2, None, None, 0.5),
    (0, 10.3, None, None, 1.0),
]


def _mass(log_msun, with_h):
    """A stored mass for log10 h-free Msun: in 1e10 Msun/h (x h) or in 1e10 Msun."""
    if log_msun is None:
        return 0.0
    return 10 ** (log_msun - 10) * (H if with_h else 1.0)


def galaxies(rows, fields=DTYPE):
    """A structured array of galaxies from rows of (type, log M, log x, log y, rate)."""
    data = np.zeros(len(rows), dtype=DTYPE)
    for i, (kind, mass, x, y, rate) in enumerate(rows):
        data[i] = (kind, _mass(mass, True), _mass(x, True), _mass(y, False), rate)
    names = [name for name, _ in fields]
    out = np.zeros(len(rows), dtype=fields)
    for name in names:
        out[name] = data[name]
    return out


def extra_density_statistic():
    """A density of a mass property, so the h conversion of masses enters a density too."""
    return {
        "name": "mdens",
        "kind": "density",
        "property": "MassField",
        "snapshots": [4],
        "target": {
            "table": "fixdensity",
            "y": "log10_sfrd",
            "comparison_window": [0.0, 2.0],
            "matches": [{"snapshot": 4, "rows": [0], "window": [0.0, 0.08]}],
            "conversion": {"y": none_conversion("h power not stated", "log10")},
        },
    }


def fixture_spec_raw():
    """The fixture spec: :func:`good_spec` plus a mass density."""
    raw = good_spec()
    raw["statistics"].append(extra_density_statistic())
    return raw


def write_fixture_root(root: Path) -> None:
    """The fixture repository, with Mimic's plotting helpers copied in."""
    write_fixture_repository(root)
    for name in HELPER_MODULES:
        relative = HELPER_DIRECTORY / f"{name}.py"
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO_ROOT / relative, root / relative)


COLUMNS_FILE = "bench/mimic-bench/specs/extensions/selection_fraction_columns.py"
"""The outside kind's training-side file, relative to the repository root."""

CONSTANT_FILE = "bench/mimic-bench/tests/extensions/constant_fraction.py"
"""The file registering the target function ``constant_fraction``, relative to the repository
root."""

NUMBER_0 = [("z_min", "number", 0, "false"), ("z_max", "number", 0, "false")]
"""The redshift interval columns of a snapshot-matched table (h power 0)."""

EXTRA_TABLES = {
    # A mass function with h powers not stated (so `none` conversions are allowed), its middle
    # phi zero: a non-positive linear value.
    "fixmfz": (
        sidecar(MF_NOT_STATED),
        "log10_mass,phi,sigma_phi\n9.05,0.02,0.002\n9.15,0.0,0.001\n9.25,0.005,0.0005\n",
    ),
    # A log10 mass function with every kind of error column: a symmetric log error, an
    # asymmetric pair, two summable components and a linear error.
    "fixlog": (
        sidecar(
            [
                ("log10_mass", "number", "not stated", "true"),
                ("log10_phi", "number", "not stated", "true"),
                ("err_log", "number", "not stated", "true"),
                ("err_up", "number", "not stated", "true"),
                ("err_low", "number", "not stated", "true"),
                ("comp_a", "number", "not stated", "true"),
                ("comp_b", "number", "not stated", "true"),
                ("sigma_lin", "number", "not stated", "false"),
            ]
        ),
        "log10_mass,log10_phi,err_log,err_up,err_low,comp_a,comp_b,sigma_lin\n"
        "9.05,-2.0,0.10,0.20,0.15,0.01,0.05,0.001\n"
        "9.15,-2.2,0.12,0.10,0.30,0.02,0.04,0.002\n"
        "9.25,-2.5,0.14,0.25,0.25,0.00,0.07,0.003\n",
    ),
    # Fractions by redshift row, linear and log10, for the outside kind (snapshots 4 and 3).
    "fixfrac": (
        sidecar(
            [
                *NUMBER_0,
                ("frac", "number", 0, "false"),
                ("err_frac", "number", 0, "false"),
                ("log_frac", "number", 0, "true"),
            ]
        ),
        "z_min,z_max,frac,err_frac,log_frac\n0.0,0.1,0.3,0.02,-0.5\n0.2,0.3,0.4,0.03,-0.4\n",
    ),
    # Individual objects for a binned median with min_count 3: bin [9, 10) holds, in table row
    # order, y 6.4, 7.0, 6.0, 6.2 (x 9.1, 9.3, 9.5, 9.9; deliberately unsorted, since the bootstrap
    # draws index the bin's values in that order), bin [10, 11] two objects (x 10.2, 10.6; y 7.5,
    # 7.7), and x 8.5 (y 5.0) lies outside the edges.
    "fixobjects": (
        sidecar(
            [
                ("log10_msph", "number", "not stated", "true"),
                ("log10_mbh", "number", "not stated", "true"),
            ],
            table_h="not stated",
        ),
        "log10_msph,log10_mbh\n9.1,6.4\n9.3,7.0\n9.5,6.0\n9.9,6.2\n10.2,7.5\n10.6,7.7\n8.5,5.0\n",
    ),
    # A density by redshift row with two summable error components, as the Driver table has.
    "fixdens_err": (
        sidecar(
            [
                *NUMBER_0,
                ("log10_rho", "number", "not stated", "true"),
                ("err_a", "number", "not stated", "true"),
                ("err_b", "number", "not stated", "true"),
            ],
            table_h=0.7,
        ),
        "z_min,z_max,log10_rho,err_a,err_b\n0.02,0.08,-1.9,0.01,0.07\n0.2,0.3,-1.8,0.00,0.05\n"
        "0.9,1.1,-1.3,0.02,0.09\n",
    ),
    # A density by redshift row whose intervals hold z = 0.25 (snapshot 3) three times (rows 1,
    # 2, 3, as a compilation of surveys does), with two summable error components; row 5 also
    # holds it, with an empty err_b.
    "fixdens_rows": (
        sidecar(
            [
                *NUMBER_0,
                ("log10_rho", "number", "not stated", "true"),
                ("err_a", "number", "not stated", "true"),
                ("err_b", "number", "not stated", "true"),
            ],
            table_h=0.7,
        ),
        "z_min,z_max,log10_rho,err_a,err_b\n0.02,0.08,-1.9,0.01,0.07\n0.1,0.3,-1.8,0.00,0.05\n"
        "0.2,0.4,-1.7,0.02,0.04\n0.25,0.5,-1.6,0.03,0.06\n0.9,1.1,-1.3,0.02,0.09\n"
        "0.2,0.3,-1.75,0.01,\n",
    ),
}
"""Fixture tables beyond :data:`TABLES`: stem -> (sidecar, CSV)."""


ASSUMED = {"kind": "assumed", "sigma": 0.05, "label": "a declared tolerance of 0.05"}
"""An assumed error model for an analytic target."""


def analytic_target(**changes) -> dict:
    """The ``constant_fraction`` analytic target at 0.25."""
    target = {
        "kind": "analytic",
        "function": "constant_fraction",
        "params": {"value": 0.25},
        "label": "a constant fraction",
        "note": "the control's own constant",
    }
    target.update(changes)
    return target


def analytic_spec_raw(**changes) -> dict:
    """The fixture spec with both ``selection_fraction`` files, ``constant_fraction``'s, and a
    ``frac`` statistic (snapshots 4 and 3, z = 0 and 0.25) whose target is analytic
    (statistics[5])."""
    raw = fixture_spec_raw()
    raw["extensions"] = [FRACTION_FILE, COLUMNS_FILE, CONSTANT_FILE]
    raw["statistics"].append(fraction_statistic(target=analytic_target(**changes)))
    return raw


def model_run_spec_raw(run: str = "ab" * 32, **changes) -> dict:
    """:func:`analytic_spec_raw` with ``frac``'s target a ``model_run`` of run key ``run``."""
    raw = analytic_spec_raw()
    raw["statistics"][5]["target"] = {"kind": "model_run", "run": run, **changes}
    return raw


TABLE_SUM = {"kind": "table_sum", "columns": ["err_a", "err_b"]}
"""The summed error components of ``fixdens_err`` and ``fixdens_rows``."""


def rows_spec_raw(rows=(1, 2, 3), held_back=True, kind=None) -> dict:
    """The fixture spec with its density ``dens`` (statistics[3]; snapshots 4, 3, 2 at z = 0,
    0.25, 1) compared with ``fixdens_rows``: snapshot 4 to row 0 (its own window), snapshot 3 to
    ``rows``, snapshot 2 to row 4; err_a and err_b declared for an error model; held back unless
    ``held_back`` is False; its target kind ``kind`` when given (the table, the default, else)."""
    raw = fixture_spec_raw()
    dens = raw["statistics"][3]
    dens["held_back"] = held_back
    target = dens["target"]
    target.update(table="fixdens_rows", y="log10_rho")
    target["matches"] = [
        {"snapshot": 4, "rows": [0], "window": [0.0, 0.08]},
        {"snapshot": 3, "rows": list(rows)},
        {"snapshot": 2, "rows": [4]},
    ]
    target["columns"] = {
        "err_a": none_conversion("summable", "log10"),
        "err_b": none_conversion("summable", "log10"),
    }
    if kind is not None:
        target["kind"] = kind
    return raw


def check_raw(*statistics: dict) -> dict:
    """A check definition of ``statistics``."""
    return {"name": "a check", "statistics": list(statistics)}


def check_statistic(name: str, error_model: dict, mask: dict, **changes) -> dict:
    """One check-definition statistic, sigma_disc 0 unless changed."""
    entry = {"name": name, "sigma_disc": 0, "error_model": error_model, "mask": mask}
    entry.update(changes)
    return entry


ROWLESS_TARGET_SOURCE = """\
from mimic_bench.target_kinds import Table


class Rowless:
    \"\"\"The table target kind without the optional observed_rows capability.\"\"\"

    name = "rowless"
    default = False

    def __init__(self):
        self._table = Table()

    def provides(self, target):
        return self._table.provides(target)

    def parse(self, entry, needs, definition, ctx):
        return self._table.parse(entry, needs, definition, ctx)

    def model_coordinate(self, target, values, ctx):
        return self._table.model_coordinate(target, values, ctx)

    def observed(self, target, target_columns, error_model):
        return self._table.observed(target, target_columns, error_model)


def register(registry):
    registry.register_target_kind(Rowless())
"""
"""A test target kind: the table kind's ``observed`` and nothing more (no ``observed_rows``)."""


def fit_raw(*statistics: dict, cut=3) -> dict:
    """A fit definition of ``statistics``."""
    return {"name": "a fit", "statistics": list(statistics), "implausibility_cut": cut}


def fit_statistic(name: str, error_model: dict, mask: dict, **changes) -> dict:
    """One fit-definition statistic, weight 1 and sigma_disc 0 unless changed."""
    entry = {"name": name, "weight": 1, "sigma_disc": 0, "error_model": error_model, "mask": mask}
    entry.update(changes)
    return entry


class TargetCase(unittest.TestCase):
    """The :func:`write_fixture_root` repository with both ``selection_fraction`` files,
    ``constant_fraction``'s and :data:`EXTRA_TABLES`; loaders of specs and fit definitions, and
    refusal assertions."""

    def setUp(self):
        self.root = tmp_path(self)
        write_fixture_root(self.root)
        for relative in (FRACTION_FILE, COLUMNS_FILE, CONSTANT_FILE):
            destination = self.root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REPO_ROOT / relative, destination)
        for stem, (meta, rows) in EXTRA_TABLES.items():
            (self.root / "observations" / f"{stem}.yaml").write_text(meta)
            (self.root / "observations" / f"{stem}.csv").write_text(rows)

    def write(self, raw: dict, name: str) -> Path:
        path = tmp_path(self) / name
        path.write_text(yaml.safe_dump(raw, sort_keys=False))
        return path

    def load(self, raw: dict):
        return load_calibration_spec(self.write(raw, "spec.yaml"), self.root)

    def fit(self, spec_raw: dict, fit: dict):
        """Load ``spec_raw``, then the fit definition ``fit`` against it."""
        return load_fit_definition(self.write(fit, "fit.yaml"), self.load(spec_raw))

    def check(self, spec_raw: dict, check: dict):
        """Load ``spec_raw``, then the check definition ``check`` against it."""
        return load_check_definition(self.write(check, "check.yaml"), self.load(spec_raw))

    def assert_fit_refused(self, spec_raw: dict, fit: dict, key: str) -> str:
        """Assert ``fit`` is refused, naming the fit file first, then ``key``."""
        spec = self.load(spec_raw)
        path = self.write(fit, "fit.yaml")
        with self.assertRaises(FitDefinitionError) as caught:
            load_fit_definition(path, spec)
        message = str(caught.exception)
        self.assertTrue(message.startswith(f"{path}: "), f"file not named first: {message}")
        self.assertIn(key, message)
        return message

    def write_extension(self, relative: str, text: str) -> str:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return relative


K0, K1, K2, K3 = (f"{n:064x}" for n in (0xA0, 0xA1, 0xA2, 0xA3))
"""The fixture's run keys."""

K4 = f"{0xA4:064x}"
"""The run of row a-0003 in the four-run store (:meth:`HandStoreCase.write_four_runs`)."""


VOLUME = 1.0e6
"""The volume the floored-training store records for ``mf`` (:meth:`HandStoreCase.write_floor_runs`;
none for ``multi``)."""

OTHER_IDENTITY = "f" * 64
"""A reducer-set identity that is not the spec's."""


def stored_k0() -> dict:
    """Run K0's stored statistics, as the store holds them (NaN as None)."""
    return {
        # Counts 4, 0, 1 in [9, 9.1), [9.1, 9.2), [9.2, 9.3].
        "mf": {"counts": [4, 0, 1], "phi": [4e-3, 0.0, 1e-3]},
        "multi": {"counts": [1, 1, 1], "phi": [1e-4, 2e-4, 3e-4]},
        # min_count 2: bin [10, 11] holds one galaxy, so its median and percentiles are null.
        "median": {
            "median": [6.5, None],
            "p16": [6.16, None],
            "p84": [6.84, None],
            "count": [3, 1],
        },
        # Snapshot 2's sum is zero: no value.
        "dens": {"density": [0.7, 0.4, 0.0], "sum": [7.0, 4.0, 0.0], "sum_sq": [14.5, 16.0, 0.0]},
        "mdens": {"density": [2.0], "sum": [20.0], "sum_sq": [200.0]},
        # 3 of 10 above at snapshot 4, none of 4 at snapshot 3.
        "frac": {"n": [10, 4], "satisfying": [3, 0]},
    }


def stored_k1() -> dict:
    """Run K1's stored statistics: other values, the same empty and constant bins."""
    return {
        "mf": {"counts": [2, 0, 1], "phi": [2e-3, 0.0, 1e-3]},
        "multi": {"counts": [2, 2, 2], "phi": [2e-4, 4e-4, 6e-4]},
        # A bin whose 16th and 84th percentiles coincide: a zero variance, floored.
        "median": {"median": [7.0, None], "p16": [7.0, None], "p84": [7.0, None], "count": [2, 1]},
        "dens": {"density": [0.5, 0.1, 0.3], "sum": [5.0, 1.0, 3.0], "sum_sq": [9.0, 1.0, 5.0]},
        "mdens": {"density": [4.0], "sum": [40.0], "sum_sq": [400.0]},
        # 5 of 10, and every one of 4.
        "frac": {"n": [10, 4], "satisfying": [5, 4]},
    }


class HandStoreCase(TargetCase):
    """The :class:`TargetCase` repository and the hand-written store of ``test_training``'s module
    docstring."""

    def setUp(self):
        super().setUp()
        self.spec_path = self.write(analytic_spec_raw(), "spec.yaml")
        self.spec = load_calibration_spec(self.spec_path, self.root)
        self.store = self.spec.store
        self.identity = reducer_set_identity(self.spec)
        self.rows = {name: write_store_design(self.store, self.spec, name) for name in "ab"}
        self.write_runs()

    def write_runs(self, k0=None, k1=None, definition=None):
        """Write the fixture's runs, K0's and K1's statistics and reduction definition
        replaceable."""
        identity = self.identity
        write_store_run(
            self.store,
            K0,
            [("a", "a-0000"), ("a", "a-0001")],
            k0 or stored_k0(),
            identity,
            definition=definition,
        )
        write_store_run(
            self.store, K1, [("a", "a-0002")], k1 or stored_k1(), identity, definition=definition
        )
        write_store_run(
            self.store, K2, [("a", "a-0003")], stored_k1(), identity, status="unverified"
        )
        write_store_run(self.store, K3, [("b", "b-0000")], stored_k1(), OTHER_IDENTITY)

    def write_floor_runs(self):
        """The fixture's runs with stored edges, ``mf`` [9.1, 9.2) filled in K0 (two rows) and
        empty in K1 (one row), ``multi`` [10.049, 10.1475) empty in both, and a volume recorded for
        every statistic but ``multi``, as the reducer records one for each statistic."""
        k0, k1 = stored_k0(), stored_k1()
        k0["mf"] = {"counts": [4, 2, 1], "phi": [4e-3, 2e-3, 1e-3]}
        for stored in (k0, k1):
            stored["mf"]["edges"] = [9.0, 9.1, 9.2, 9.3]
            stored["multi"] = {
                "edges": [9.951, 10.049, 10.1475, 10.2465],
                "counts": [1, 0, 2],
                "phi": [1e-4, 0.0, 2e-4],
            }
        volumes = [
            {"name": statistic.name, "volume": {"value": VOLUME}}
            for statistic in self.spec.statistics
            if statistic.name != "multi"
        ]
        self.write_runs(k0, k1, {"statistics": volumes})

    def write_four_runs(self):
        """Set a's four rows each with its own verified run, mf [9, 9.1) holding 0, 3, 5 and 8
        objects; K0's other values in rows 0 and 2, K1's in rows 1 and 3."""
        for number, (key, count) in enumerate(zip((K0, K1, K2, K4), (0, 3, 5, 8), strict=True)):
            stored = stored_k0() if number % 2 == 0 else stored_k1()
            stored["mf"] = {
                "counts": [count, 1 + number, 1],
                "phi": [count * 1e-3, (1 + number) * 1e-3, 1e-3],
            }
            write_store_run(self.store, key, [("a", f"a-{number:04d}")], stored, self.identity)

    def data(self, sets=("a", "b"), **keywords):
        return training_data(self.spec, self.store, list(sets), **keywords)

    def column(self, data, statistic, label):
        """The index of ``(statistic, label)`` among the data's columns."""
        return [column_id(c) for c in data.columns].index((statistic, label))


BOOTSTRAP = {"kind": "bootstrap_median", "n_boot": 200, "seed": 7}
"""The binned median's error model."""


def fit_spec_raw() -> dict:
    """The fixture spec for fits: mf (fixmf, converted), multi (held back), median (fixobjects,
    min_count 3), dens (fixdens_err with err_a and err_b) and mdens (no target)."""
    raw = fixture_spec_raw()
    statistics = raw["statistics"]
    statistics[1]["held_back"] = True
    statistics[2]["min_count"] = 3
    statistics[2]["target"]["table"] = "fixobjects"
    dens = statistics[3]["target"]
    dens.update(table="fixdens_err", y="log10_rho")
    dens["columns"] = {
        "err_a": none_conversion("summable", "log10"),
        "err_b": none_conversion("summable", "log10"),
    }
    del statistics[4]["target"]
    return raw


def good_fit() -> dict:
    """The known-good fit definition on :func:`fit_spec_raw`."""
    return fit_raw(
        fit_statistic(
            "mf",
            {"kind": "table_linear", "column": "sigma_phi"},
            {"centres": [9.05, 9.15]},
            weight=2,
            sigma_disc=0.05,
        ),
        fit_statistic("median", BOOTSTRAP, {"columns": ["[9, 10)"]}),
        fit_statistic(
            "dens", {"kind": "table_sum", "columns": ["err_a", "err_b"]}, {"snapshots": [3, 4, 2]}
        ),
    )


class FitCase(TargetCase):
    """TargetCase with a table of gaps (an empty and a negative error) written in."""

    def setUp(self):
        super().setUp()
        meta = sidecar(
            [
                ("log10_mass", "number", "not stated", "true"),
                ("log10_phi", "number", "not stated", "true"),
                ("err_log", "number", "not stated", "true"),
            ]
        )
        rows = "log10_mass,log10_phi,err_log\n9.05,-2.0,-0.1\n9.15,-2.2,\n9.25,-2.5,0.1\n"
        (self.root / "observations" / "fixgaps.yaml").write_text(meta)
        (self.root / "observations" / "fixgaps.csv").write_text(rows)

    def refused(self, fit: dict, key: str, spec_raw: dict | None = None) -> str:
        return self.assert_fit_refused(spec_raw or fit_spec_raw(), fit, key)


def stored_k5() -> dict:
    """Held-out run K5's statistics: K1's, with other mass-function and fraction values, and no
    galaxy at the fraction's snapshot 3 (so that column has no held-out value)."""
    statistics = stored_k1()
    statistics["mf"] = {"counts": [3, 0, 1], "phi": [3e-3, 0.0, 1e-3]}
    statistics["frac"] = {"n": [10, 0], "satisfying": [4, 0]}
    return statistics


K5 = f"{0xA5:064x}"
"""The held-out run of row b-0001."""


CRITERION = {"coverage_min": 0.9, "false_exclusion_max": 0.05, "sharpness_max": 1.3, "min_runs": 2}
"""A validation criterion for the command tests' fit definitions."""


def strict_json(path):
    """``path`` read as strict JSON (NaN and infinities refused)."""

    def refuse(constant):
        raise ValueError(f"{path}: {constant} is not strict JSON")

    return json.loads(path.read_text(), parse_constant=refuse)


def cli_fit() -> dict:
    """The command tests' fit definition: mf's three bins (two unsupported by an emulator trained
    on set a: [9.1, 9.2) sparse, [9.2, 9.3) constant) and frac's two snapshots (snap003 without a
    held-out value)."""
    return fit_raw(
        fit_statistic(
            "mf",
            {"kind": "table_linear", "column": "sigma_phi"},
            {"centres": [9.05, 9.15, 9.25]},
            sigma_disc=0.05,
        ),
        fit_statistic("frac", ASSUMED, {"snapshots": [4, 3]}),
    )


def write_gate_record(store, emulator_id, fit, status, held_out_set="b", **changes):
    """A validation record of the current format with the fields the gate reads, for ``fit``,
    written under the fit's directory; ``changes`` replace top-level fields. Returns its path."""
    document = {
        "format_version": validation.FORMAT_VERSION,
        "emulator": emulator_id,
        "held_out_set": held_out_set,
        "fit_definition": {"identity": fit.identity},
        "verdict": {"status": status, "marginal": False, "clauses": []},
        **changes,
    }
    path = validation.validation_path(store, emulator_id, held_out_set, fit.identity)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document))
    return path


class CommandCase(HandStoreCase):
    """The :class:`HandStoreCase` store with K5 listing b-0001, and a fit definition."""

    def setUp(self):
        super().setUp()
        write_store_run(self.store, K5, [("b", "b-0001")], stored_k5(), self.identity)
        self.fit_path = self.write(cli_fit(), "fit.yaml")

    def main(self, *arguments):
        stdout, stderr = io.StringIO(), io.StringIO()
        argv = ["emulate", "--spec", str(self.spec_path), *arguments]
        with mock.patch.object(cli, "REPO_ROOT", self.root):
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                status = cli.main(argv)
        return status, stdout.getvalue(), stderr.getvalue()

    def fitted(self) -> str:
        """Fit and save an emulator on set a; return its id."""
        status, out, err = self.main("--train", "a", "--restarts", "0")
        self.assertEqual(status, 0, err)
        return out.split("emulator ")[1].split()[0]

    def record_path(self, identity: str, held_out_set: str = "b", fit_path=None):
        """The validation record of emulator ``identity`` on ``held_out_set`` under the fit."""
        fit = load_fit_definition(fit_path or self.fit_path, self.spec)
        return validation.validation_path(self.store, identity, held_out_set, fit.identity)

    def records(self, identity: str) -> list:
        """Every validation record of emulator ``identity``, legacy files included."""
        directory = self.store / EMULATORS / identity
        return sorted(directory.glob("validation*.json")) + sorted(
            (directory / "validation").rglob("*.json")
        )

    def validation_file(self, identity: str):
        return strict_json(self.record_path(identity))


FIXTURE_DESCRIPTION = "fixture description of {name}"
FIXTURE_REASON = "fixture reason for {name}, from the test's own ranges file"

SAVED_EMULATOR = re.compile(r"emulator ([0-9a-f]{64}) \(")


NUMBER = re.compile(r"(?<![\w.\-+])[-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:e[-+]?\d+)?")
"""A number as the report writes one (``_format``: an integer, or ``%.6g``)."""


def fit_of(sigma_disc: float = 100.0) -> dict:
    return {
        "name": "report fit",
        "statistics": [
            {
                "name": "smf_z0",
                "weight": 1,
                "sigma_disc": sigma_disc,
                "error_model": {"kind": "table_linear", "column": "sigma_phi"},
                "mask": {"centres": [9.55, 10.05]},
            }
        ],
        "implausibility_cut": 3,
    }


CHECK = {
    "name": "report check",
    "statistics": [
        {
            "name": "sfrd",
            "sigma_disc": 0,
            "error_model": {
                "kind": "table_sum",
                "columns": ["err_poisson", "err_cosmic_variance", "err_agn"],
            },
            "mask": {"snapshots": [63, 58]},
        }
    ],
}


_BUILT: dict = {}
"""The fixture's attributes, built by the first :class:`ReportCase` subclass and shared."""


class ReportCase(unittest.TestCase):
    """The stored outputs described in the test_report module docstring, made once per test
    process (``test_compare`` and ``test_predict`` share them), and the report of them all."""

    @classmethod
    def setUpClass(cls):
        if not _BUILT:
            before = set(vars(cls))
            with in_process_mimic():
                cls.build()
            _BUILT.update({k: v for k, v in vars(cls).items() if k not in before})
        for name, value in _BUILT.items():
            setattr(cls, name, value)

    @classmethod
    def build(cls):
        cls.base = process_tmp_path()
        raw = raw_mini_spec()
        raw["store"] = str(cls.base / "store")
        raw["box"] = {"first_file": 0, "last_file": 3}
        sfrd = raw["statistics"][1]
        sfrd["held_back"] = True
        sfrd["target"]["matches"][0] = {"snapshot": 63, "rows": [0, 1], "window": [0.0, 0.14]}
        cls.spec_path = cls.base / "spec.yaml"
        cls.spec_path.write_text(yaml.safe_dump(raw, sort_keys=False))
        cls.root = fake_mimic_root(
            cls.base, fake_calibration_mimic_script(), calibration_spec=cls.spec_path
        )
        ranges_path = cls.root / "models" / "sage16" / "parameter_ranges.yaml"
        ranges = yaml.safe_load(ranges_path.read_text())
        for entry in ranges["parameters"]:
            entry["description"] = FIXTURE_DESCRIPTION.format(name=entry["name"])
            entry["reason"] = FIXTURE_REASON.format(name=entry["name"])
        ranges_path.write_text(yaml.safe_dump(ranges, sort_keys=False))
        cls.spec = spec = load_calibration_spec(cls.spec_path, cls.root)
        cls.store = spec.store
        rng = np.random.default_rng(3)
        write_proposed_design(
            spec, "train", [[*rng.random(12).tolist(), u] for u in rng.random(16)]
        )
        assert run_named_set(spec, "train", workers=4, report=lambda _: None).status == 0
        lines = []
        assert (
            emulate_command(cls.spec_path, cls.root, ["train"], restarts=0, report=lines.append)
            == 0
        ), lines
        cls.emulator = next(m.group(1) for m in map(SAVED_EMULATOR.match, lines) if m)
        cls.fit_path = cls.base / "fit.yaml"
        cls.fit_path.write_text(yaml.safe_dump(fit_of(), sort_keys=False))
        cls.other_fit_path = cls.base / "other-fit.yaml"
        cls.other_fit_path.write_text(yaml.safe_dump(fit_of(50.0), sort_keys=False))
        check_path = cls.base / "check.yaml"
        check_path.write_text(yaml.safe_dump(CHECK, sort_keys=False))
        spec_fit = ["--spec", str(cls.spec_path), "--fit", str(cls.fit_path)]
        cls.command(
            "region",
            *spec_fit,
            "--emulator",
            cls.emulator,
            "--n",
            "256",
            "--posterior",
            "--ess",
            "20",
            "--min-draws",
            "400",
            "--max-steps",
            "60",
        )
        cls.command(
            "sensitivity",
            "--spec",
            str(cls.spec_path),
            "--emulator",
            cls.emulator,
            "--n",
            "64",
            "--draws",
            "2",
        )
        [cls.region] = sorted((cls.store / "regions").iterdir())
        cls.command(
            "benchmark",
            *spec_fit,
            "--emulator",
            cls.emulator,
            "--region",
            str(cls.region),
            "--size",
            "2",
            "--generations",
            "1",
            "--starts",
            "1",
            "--polish-max-iterations",
            "1",
            "--workers",
            "4",
        )
        [cls.benchmark] = sorted((cls.store / "benchmarks").glob("*/benchmark.json"))
        cls.command(
            "check",
            "--spec",
            str(cls.spec_path),
            "--check",
            str(check_path),
            "--benchmark",
            str(cls.benchmark),
        )
        cls.command(
            "confirm",
            "--spec",
            str(cls.spec_path),
            "--fit",
            str(cls.fit_path),
            "--benchmark",
            str(cls.benchmark),
            "--box",
            "0,7",
        )
        [cls.check] = sorted((cls.store / "checks").glob("*/check.json"))
        [cls.confirm] = sorted((cls.store / "benchmarks").glob("*/confirm-*.json"))
        [cls.sensitivity] = sorted((cls.store / "emulators").glob("*/sensitivity-*.json"))
        cls.runs_before = cls.runs_logged()
        cls.store_before = cls.store_digest()
        cls.out = cls.base / "report"
        cls.status, cls.stdout, cls.stderr = cls.report_main(cls.out, *cls.every_input())
        cls.runs_after = cls.runs_logged()  # the other modules sharing this fixture run Mimic
        cls.store_after = cls.store_digest()
        cls.markdown = (cls.out / "report.md").read_text()

    @classmethod
    def command(cls, *argv):
        status, out, err = cls.main(*argv)
        assert status == 0, (argv[0], out, err)

    @classmethod
    def main(cls, *argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cli, "REPO_ROOT", cls.root):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                status = cli.main(list(argv))
        return status, out.getvalue(), err.getvalue()

    @classmethod
    def every_input(cls) -> list:
        return [
            "--region",
            str(cls.region),
            "--sensitivity",
            str(cls.sensitivity),
            "--benchmark",
            str(cls.benchmark),
            "--check",
            str(cls.check),
            "--confirm",
            str(cls.confirm),
        ]

    @classmethod
    def report_main(cls, out, *arguments, fit=None):
        return cls.main(
            "report",
            "--spec",
            str(cls.spec_path),
            "--fit",
            str(fit or cls.fit_path),
            "--out",
            str(out),
            *arguments,
        )

    @classmethod
    def runs_logged(cls) -> int:
        path = cls.root / FAKE_MIMIC_RUNS
        return len(path.read_text().splitlines()) if path.exists() else 0

    @classmethod
    def store_digest(cls) -> dict:
        """Every file under the store with its SHA-256."""
        return {
            str(path.relative_to(cls.store)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(cls.store.rglob("*"))
            if path.is_file()
        }

    def json_of(self, path: Path) -> dict:
        return json.loads(Path(path).read_text())

    def free_text(self) -> list:
        return [text for p in self.spec.parameters.searched for text in (p.description, p.reason)]


MINI_SPEC = Path(__file__).resolve().parent / "specs" / "mini-store-test.yaml"
"""The test calibration spec: sage16 on mini-Millennium files 0-7, ``smf_z0`` and ``sfrd``."""


BHBM = {
    "name": "bhbm_z0",
    "kind": "binned_median",
    "x_property": "BulgeMass",
    "y_property": "BlackHoleMass",
    "snapshots": [63],
    "bins": {
        "edges": [9.0, 9.25, 9.5, 9.75, 10.0, 10.25, 10.5, 10.75, 11.0, 11.25, 11.5, 11.75, 12.0]
    },
    "min_count": 5,
    "target": {
        "table": "bhbm_davis19_sahu19",
        "x": "log10_msph",
        "y": "log10_mbh",
        "comparison_window": [0.0, 0.1],
        "conversion": {
            "x": {"function": "none", "note": "h-free"},
            "y": {"function": "none", "note": "h-free", "scale": "log10"},
        },
    },
}
"""A binned median at snapshot 63 (no new snapshot), whose sparse bins give NaN medians."""


def raw_mini_spec() -> dict:
    """A fresh mutable copy of the test spec."""
    return yaml.safe_load(MINI_SPEC.read_text())


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class StoreCase(unittest.TestCase):
    """A fake Mimic root carrying the test spec, a spec copy whose store is temporary, and
    helpers to run the command and read the store."""

    extra_statistics: list = []

    def setUp(self):
        self.base = tmp_path(self)
        raw = raw_mini_spec()
        raw["statistics"] += self.extra_statistics
        raw["store"] = str(self.base / "store")
        self.spec_path = self.write_spec(raw)
        self.root = fake_mimic_root(
            self.base, fake_calibration_mimic_script(), calibration_spec=self.spec_path
        )
        self.store = self.base / "store"

    def write_spec(self, raw: dict, name: str = "spec.yaml") -> Path:
        path = self.base / name
        path.write_text(yaml.safe_dump(raw, sort_keys=False))
        return path

    def spec(self, path: Path | None = None):
        return load_calibration_spec(path or self.spec_path, self.root)

    def command(self, *extra: str, spec: Path | None = None, set_name: str = "test"):
        """Run ``mimic-bench.py run`` against the fake root; return (status, stdout, stderr)."""
        arguments = ["run", "--spec", str(spec or self.spec_path), "--set", set_name]
        arguments += ["--workers", "2", "--timeout-s", "60", *extra]
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cli, "REPO_ROOT", self.root):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                status = cli.main(arguments)
        return status, out.getvalue(), err.getvalue()

    def assert_counts(self, out: str, **expected: int) -> None:
        """The counts named in ``expected`` (``reused``, ``reduced``, ``run``, ``failed``,
        ``skipped``) are those on the summary line of ``out``."""
        counts = summary_counts(out)
        self.assertEqual({name: counts[name] for name in expected}, expected, out)

    def mode(self, text: str) -> None:
        path = self.root / FAKE_MIMIC_MODE
        if text:
            path.write_text(text)
        elif path.exists():
            path.unlink()

    def runs_logged(self) -> int:
        path = self.root / FAKE_MIMIC_RUNS
        return len(path.read_text().splitlines()) if path.exists() else 0

    def keys(self) -> list[str]:
        runs = self.store / "runs"
        return sorted(p.name for p in runs.iterdir()) if runs.is_dir() else []

    def record(self, key: str) -> dict:
        return json.loads((self.store / "runs" / key / "record.json").read_text())

    def planned(self, spec=None):
        """The command's plan for set ``test``, computed as the command computes it."""
        spec = spec or self.spec()
        template = parse_template(spec.template.read_bytes(), spec.template)
        executable = sha256((self.root / "mimic").read_bytes())
        inputs = store_inputs_module.prepare_inputs(spec).inputs_sha256
        return plan_runs(spec, template, sobol_design(spec, "test"), executable, inputs)


class InProcessStoreCase(StoreCase):
    """A :class:`StoreCase` whose fake ``./mimic`` runs in-process
    (:func:`common.in_process_mimic`), for the classes whose time is process starts; a test that
    sleeps or signals restores the real runner (:func:`common.real_mimic`)."""

    def setUp(self):
        super().setUp()
        self.enterContext(in_process_mimic())


def probe_mimic(cls):
    """Run the template once on one tree file, for the test class ``cls`` (its ``root`` and
    ``base``); skip when the executable was built for another model or simulation."""
    spec = load_calibration_spec(MINI_SPEC, cls.root)
    template = yaml.load(spec.template.read_text(), Loader=yaml.BaseLoader)
    output = cls.base / "probe"
    template["output"]["output_directory"] = str(output)
    template["output"]["snapshot_list"] = ["63"]
    template["input"] = {"first_file": "0", "last_file": "0"}
    run_file = cls.base / "probe.yaml"
    run_file.write_text(dump_calibration_run_file(template))
    result = subprocess.run(
        ["./mimic", "-q", str(run_file)],
        cwd=cls.root,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    log = result.stdout + result.stderr
    if result.returncode != 0:
        if "this executable was built" in log:
            raise unittest.SkipTest(
                f"./mimic was built for another model or simulation: {log.strip()[-300:]}"
            )
        raise AssertionError(f"the probe run failed (exit {result.returncode}): {log[-2000:]}")
    with h5py.File(output / "model.hdf5", "r") as handle:
        attributes = handle["RunProperties"].attrs
        # Mimic writes each string attribute as a one-element array of bytes.
        found = tuple(
            np.asarray(attributes[name]).reshape(-1)[0].decode()
            for name in ("ModelName", "SimulationName")
        )
    if found != ("sage16", "mini-millennium"):
        raise unittest.SkipTest(f"./mimic was built for {found}, not sage16/mini-millennium")


SUBSTEPS = 14
"""The region's SubSteps value (the test spec's range is [10, 20])."""


BOX = (0.3, 0.7)
"""Every searched parameter's unit range in the fixture region."""


def mini_fit() -> dict:
    """A fit definition on the test spec: smf_z0 at two bins of Baldry et al.'s table."""
    return {
        "name": "mini fit",
        "statistics": [
            {
                "name": "smf_z0",
                "weight": 1,
                "sigma_disc": 0.1,
                "error_model": TABLE_LINEAR,
                "mask": {"centres": [9.55, 10.05]},
            }
        ],
        "implausibility_cut": 3,
    }


def write_region_directory(
    directory: Path,
    spec,
    fit,
    emulator: str,
    *,
    empty: bool = False,
    seed: int = 0,
    substeps: int = SUBSTEPS,
    changes: dict | None = None,
    free: int | None = None,
    chain: np.ndarray | None = None,
    thinning: int = 1,
    levels: tuple[float, ...] = (0.68, 0.9, 0.9974),
) -> Path:
    """A region directory with the fields ``region --posterior`` writes and the benchmark reads:
    ``region.json`` (the spec file's SHA-256 and current reducer-set identity, SubSteps
    ``substeps``, each parameter's unit range :data:`BOX`, or none when ``empty``; with ``free``,
    only the first ``free`` parameters' ranges are :data:`BOX` and every other one is the single
    value [0.5, 0.5], a width that only shapes this record, since a search covers the whole unit
    cube; ``changes`` replaces top-level fields), ``posterior-draws.npz`` (``chain`` stored every
    ``thinning``-th step; by default a chain of 50 steps x 8 walkers uniform in the box, then the
    inert coordinate's column uniform on [0, 1], drawn after the searched columns so those are the
    same as without it) and ``posterior.json`` (format 2, recording the region's identities and
    SHA-256, the draws' SHA-256, the searched parameters, the inert coordinate's name and column and
    the summary of the whole ``chain`` at ``levels``)."""
    names = [parameter.name for parameter in spec.parameters.searched]
    identity = reducer_set_identity(spec)
    ranges = None
    if not empty:
        ranges = [
            {
                "name": name,
                "scale": "linear",
                "unit": list(BOX) if free is None or index < free else [0.5, 0.5],
            }
            for index, name in enumerate(names)
        ]
    region = {
        "format_version": 1,
        "fit_definition": {"identity": fit.identity},
        "emulator": emulator,
        "searched": names,
        "settings": {"n": 256, "seed": seed, "substeps": substeps, "inert": 0.5},
        "spec": {"source": str(spec.source), "sha256": sha256_bytes(spec.source.read_bytes())},
        "reducer_set_identity": identity,
        "training": {"identity": "1" * 64, "sets": ["fixture"]},
        "volume": {
            "fraction": 0.0 if empty else 0.1,
            "interval": [0.0, 0.2],
            "non_implausible": 0 if empty else 26,
            "sample": 256,
        },
        "ranges": ranges,
        **(changes or {}),
    }
    directory.mkdir(parents=True, exist_ok=True)
    region_bytes = (json.dumps(region, indent=2) + "\n").encode()
    (directory / "region.json").write_bytes(region_bytes)
    if chain is None:
        low, high = (0.0, 1.0) if empty else BOX
        rng = np.random.default_rng(seed)
        searched = rng.uniform(low, high, size=(50, 8, len(names)))
        chain = np.concatenate([searched, rng.uniform(0.0, 1.0, size=(50, 8, 1))], axis=2)
    buffer = io.BytesIO()
    np.savez(buffer, chain=chain[::thinning])
    (directory / "posterior-draws.npz").write_bytes(buffer.getvalue())
    levels = list(levels)
    summary = summarise(Draws(chain, sampled_parameters(spec), None, inert=True), levels)
    posterior = {
        "format_version": 2,
        "spec": region["spec"],
        "reducer_set_identity": region["reducer_set_identity"],
        "fit_definition": region["fit_definition"],
        "searched": names,
        "inert": {"name": spec.inert_control.name, "column": len(names)},
        "region": {"file": str(directory / "region.json"), "sha256": sha256_bytes(region_bytes)},
        "npz": {"file": "posterior-draws.npz", "sha256": sha256_bytes(buffer.getvalue())},
        "levels": levels,
        "settings": {"walkers": 8},
        "convergence": {"converged": True, "draws_short": False, "shortfall": []},
        "summary": summary.as_json(),
    }
    (directory / "posterior.json").write_text(json.dumps(posterior, indent=2) + "\n")
    return directory


def replant_region(
    source: Path,
    directory: Path,
    spec,
    fit,
    *,
    chain: np.ndarray | None = None,
    levels: list | None = None,
    region: dict | None = None,
    posterior: dict | None = None,
) -> Path:
    """A copy at ``directory`` of the region directory ``source`` (written by ``region
    --posterior``), rewritten as a region of ``spec`` under ``fit`` (loaded against ``spec``).

    ``region.json`` records ``spec``'s file, its SHA-256 and current reducer-set identity and
    ``fit``'s identity, with ``region``'s top-level fields replaced; ``region.npz`` is copied;
    ``posterior-draws.npz`` holds ``chain`` (the source's whole stored chain when None, else shape
    (steps, walkers, searched parameters and the inert coordinate)); ``posterior.json`` records the
    new files' SHA-256 and the same identities, ``levels`` (the source's when None) and the summary
    of ``chain`` at them (with no non-implausible ranges), with ``posterior``'s top-level fields
    replaced. The convergence block is the source's.
    """
    source, directory = Path(source), Path(directory)
    directory.mkdir(parents=True)
    old_region = json.loads((source / REGION_JSON).read_text())
    old_posterior = json.loads((source / "posterior.json").read_text())
    if chain is None:
        chain = np.load(source / "posterior-draws.npz")["chain"]
    identities = {
        "spec": {"source": str(spec.source), "sha256": sha256_bytes(spec.source.read_bytes())},
        "reducer_set_identity": reducer_set_identity(spec),
    }
    document = {
        **old_region,
        **identities,
        "fit_definition": {**old_region["fit_definition"], "identity": fit.identity},
        **(region or {}),
    }
    region_bytes = (json.dumps(document, indent=2) + "\n").encode()
    (directory / REGION_JSON).write_bytes(region_bytes)
    shutil.copyfile(source / "region.npz", directory / "region.npz")
    buffer = io.BytesIO()
    np.savez(buffer, chain=chain)
    (directory / "posterior-draws.npz").write_bytes(buffer.getvalue())
    levels = list(levels or old_posterior["levels"])
    summary = summarise(Draws(chain, sampled_parameters(spec), None, inert=True), levels)
    record = {
        **old_posterior,
        **identities,
        "fit_definition": {**old_posterior["fit_definition"], "identity": fit.identity},
        "region": {"file": str(directory / REGION_JSON), "sha256": sha256_bytes(region_bytes)},
        "npz": {**old_posterior["npz"], "sha256": sha256_bytes(buffer.getvalue())},
        "levels": levels,
        "summary": summary.as_json(),
        **(posterior or {}),
    }
    (directory / "posterior.json").write_text(json.dumps(record, indent=2) + "\n")
    return directory


def hold_all_but_first(ranges_path: Path, count: int) -> None:
    """Rewrite a ``parameter_ranges.yaml`` so only its first ``count`` searched parameters stay
    searched; the others are held at the run file's value."""
    seen = []

    def keep(match):
        seen.append(match)
        return match.group(0) if len(seen) <= count else "searched: false"

    ranges_path.write_text(re.sub(r"searched: true", keep, ranges_path.read_text()))


class BenchmarkCase(unittest.TestCase):
    """A fake Mimic root with the test spec, a fixture emulator, a fit and a region directory.

    The fake ``./mimic`` runs in-process (:func:`common.in_process_mimic`): these classes launch it
    hundreds of times.

    The fixture emulator records training set ``fixture`` with training identity
    :data:`FIXTURE_TRAINING` and is fitted to analytic functions, so no stored run gives it
    training data: the training identity its sets give now under the current code (what
    :func:`mimic_bench.region.emulator_training` reads) is simulated, as
    ``self.current_training`` (the recorded one unless a test changes it, to simulate a stale
    emulator)."""

    FIXTURE_TRAINING = "1" * 64
    """The training identity :func:`common.save_fixture_emulator` records."""

    SEARCHED = 2
    """The parameters the fixture root's ``parameter_ranges.yaml`` searches: the first two. The
    shipped file searches twelve, and a polish over twelve dimensions makes every benchmark
    several times slower for no gain here (``test_polish`` and :class:`TestBenchmarkWithMimic`
    cover the full dimension)."""

    FREE = SEARCHED
    """The fixture region's free parameters (:func:`write_region_directory`'s ``free``): all of
    the searched ones."""

    @staticmethod
    def cube(region):
        """The unit cube over the region's searched parameters: every search's box."""
        return ((0.0, 1.0),) * len(region.names)

    QUICK = (
        "--size",
        "3",
        "--generations",
        "2",
        "--workers",
        "3",
        "--starts",
        "1",
        "--polish-max-iterations",
        "1",
    )
    """Three searches of 3 particles and 2 batches, each polishing one start for one iteration."""

    SMALL = (
        "--size",
        "2",
        "--generations",
        "1",
        "--workers",
        "3",
        "--starts",
        "1",
        "--polish-max-iterations",
        "1",
    )
    """Three searches of 2 particles and 1 batch, each polishing one start for one iteration."""

    POLISHED = (
        "--size",
        "5",
        "--generations",
        "1",
        "--workers",
        "4",
        "--starts",
        "2",
        "--start-separation",
        "0.25",
        "--polish-max-iterations",
        "2",
    )
    """Three searches of 5 particles and 1 batch, each polishing two starts (at least a quarter of a
    gate unit apart) for at most two iterations."""

    BOX = None
    """The spec's box ``(first, last)``, or None for the test spec's own (files 0-7)."""

    def setUp(self):
        self.enterContext(in_process_mimic())
        self.base = tmp_path(self)
        raw = raw_mini_spec()
        raw["store"] = str(self.base / "store")
        if self.BOX is not None:
            raw["box"] = {"first_file": self.BOX[0], "last_file": self.BOX[1]}
        self.spec_path = self.base / "spec.yaml"
        self.spec_path.write_text(yaml.safe_dump(raw, sort_keys=False))
        self.root = fake_mimic_root(
            self.base, fake_calibration_mimic_script(), calibration_spec=self.spec_path
        )
        hold_all_but_first(self.root / "models/sage16/parameter_ranges.yaml", self.SEARCHED)
        self.spec = load_calibration_spec(self.spec_path, self.root)
        self.store = self.spec.store
        self.fit_path = self.base / "fit.yaml"
        self.fit_path.write_text(yaml.safe_dump(mini_fit(), sort_keys=False))
        self.fit = load_fit_definition(self.fit_path, self.spec)
        label = [o.column.label for o in self.fit.observed("smf_z0")][0]
        self.emulator = save_fixture_emulator(
            self.spec, {("smf_z0", label): lambda v: v["u_SubSteps"]}, points=16
        )
        self.region = write_region_directory(
            self.store / "regions" / "fixture", self.spec, self.fit, self.emulator, free=self.FREE
        )
        self.identity = reducer_set_identity(self.spec)
        self.current_training = self.FIXTURE_TRAINING
        self.training_reads = []

        def training_now(spec, store, sets, options=None):
            self.training_reads.append(list(sets))
            return SimpleNamespace(identity=self.current_training, runs=(), inputs_sha256=None)

        patcher = mock.patch.object(region_module, "training_data", side_effect=training_now)
        patcher.start()
        self.addCleanup(patcher.stop)

    def main(self, *arguments, region=None):
        argv = ["benchmark", "--spec", str(self.spec_path), "--fit", str(self.fit_path)]
        argv += ["--emulator", self.emulator, "--region", str(region or self.region), *arguments]
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cli, "REPO_ROOT", self.root):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                status = cli.main(argv)
        return status, out.getvalue(), err.getvalue()

    def runs_logged(self) -> int:
        path = self.root / FAKE_MIMIC_RUNS
        return len(path.read_text().splitlines()) if path.exists() else 0

    def designs(self) -> dict:
        directory = self.store / "designs"
        if not directory.is_dir():
            return {}
        return {path.name: path.read_bytes() for path in sorted(directory.iterdir())}

    def benchmark_files(self) -> list:
        return sorted((self.store / "benchmarks").glob("*/benchmark.json"))

    def set_names(self) -> set:
        return {name[:-4] for name in self.designs() if name.endswith(".csv")}


U_SUBSTEPS_20 = (math.log10(20) - math.log10(10)) / (math.log10(50) - math.log10(10))
"""SubSteps 20's unit coordinate in [10, 50], as the design maps a run's SubSteps: log10(2) /
log10(5) = 0.4306765580733931 (to the rounding of that formula)."""

RADIUS = 0.3
"""The disc emulator's non-implausible radius in the unit square."""


def column(label: str, statistic: str = "s") -> TargetColumn:
    return TargetColumn(label, statistic, statistic, None, None)


class FakeEmulator:
    """An emulator with exact means and variances: ``mean(X)`` of the full inputs gives every
    column's mean, ``var_emu`` and ``nugget`` are per column (``var_emu`` constant over points).
    It counts and keeps every point it predicts."""

    def __init__(self, inputs, columns, mean, var_emu, nugget, unsupported=()):
        self.inputs = tuple(inputs)
        self.columns = tuple(columns)
        self.unsupported = tuple(Unsupported(c, "sparse", 0.5) for c in unsupported)
        skipped = {(c.statistic, c.label) for c in unsupported}
        self.supported = tuple(
            (c.statistic, c.label) for c in self.columns if (c.statistic, c.label) not in skipped
        )
        self.mean = mean
        self.var_emu = np.asarray(var_emu, dtype=np.float64)
        self.nugget = np.asarray(nugget, dtype=np.float64)
        self.identity = "e" * 64
        self.reducer_set_identity = "r" * 64
        self.predicted = []

    def full_inputs(self, points, conditioned=None):
        return MultiEmulator.full_inputs(self, points, conditioned)

    def predict(self, points, conditioned=None, columns=None):
        full = self.full_inputs(points, conditioned)
        self.predicted.append(full)
        names = [(c.statistic, c.label) for c in self.columns]
        picks = [names.index(tuple(name)) for name in (columns or self.supported)]
        mean = self.mean(full)[:, picks]
        var = np.broadcast_to(self.var_emu[picks], mean.shape).copy()
        return Prediction(tuple(self.columns[k] for k in picks), mean, var, self.nugget[picks])


def training(inputs, x, v, columns) -> TrainingData:
    """Training data for the fixture: every column supported, targets 0 where the variance is finite
    and NaN elsewhere, and placeholder identities."""
    x = np.asarray(x, dtype=np.float64)
    v = np.asarray(v, dtype=np.float64)
    return TrainingData(
        sets=("fixture",),
        inputs=tuple(inputs),
        X=x,
        Y=np.where(np.isfinite(v), 0.0, np.nan),
        V=v,
        columns=tuple(columns),
        runs=(),
        excluded=(),
        supported=(True,) * len(columns),
        unsupported=(),
        floored=(0,) * len(columns),
        reducer_set_identity="r" * 64,
        code={},
        identity="1" * 64,
    )


def fit(spec, statistics, cut=3.0) -> FitDefinition:
    """A fit definition built directly: ``statistics`` is ``[(name, sigma_disc, [(column, z,
    sigma_obs), ...]), ...]``."""
    entries = tuple(
        FitStatistic(
            name,
            1.0,
            sigma_disc,
            None,
            tuple(c.label for c, _, _ in observed),
            tuple(ObservedColumn(c, z, sigma, {}, None) for c, z, sigma in observed),
            (),
        )
        for name, sigma_disc, observed in statistics
    )
    return FitDefinition(Path("fit.yaml"), "direct", entries, cut, "d" * 64, {}, spec)


class AnalyticCase(TargetCase):
    """The :class:`TargetCase` repository and the analytic fixture spec (inputs u_Alpha, u_Gamma,
    u_SubSteps, u_Inert)."""

    def setUp(self):
        super().setUp()
        self.spec = self.load(analytic_spec_raw())
        self.inputs = input_names(self.spec)
        self.assertEqual(self.inputs, ("u_Alpha", "u_Gamma", "u_SubSteps", "u_Inert"))


C0, C1, C2 = column("c0"), column("c1"), column("c2", "t")
C3, C4, C5 = column("c3"), column("c4"), column("c5")
"""c0..c3 and c4 (unsupported) are emulated; c5 is not; c3 has no finite training noise."""

POINT = [0.2, 0.2, 1.0, 0.0]
"""The hand-worked point: u_Alpha, u_Gamma 0.2; u_SubSteps 1; u_Inert 0."""

HAND_X = [[0.1, 0.1, 0.0, 0.9], [0.9, 0.9, 1.0, 0.1], [0.5, 0.5, 0.5, 0.5]]
HAND_V = [
    [0.04, np.nan, 0.01, np.nan, 0.5],
    [0.09, 0.16, np.nan, np.nan, 0.5],
    [np.nan, np.nan, 0.25, np.nan, 0.5],
]
"""Three training runs r0, r1, r2 and their noise variances in c0, c1, c2, c3, c4.

From POINT, in the searched coordinates (u_Alpha, u_Gamma): r0 at distance sqrt(0.02) = 0.141,
r1 at sqrt(0.98) = 0.990, r2 at sqrt(0.18) = 0.424. In all four coordinates, r2 is nearest at
sqrt(0.68) = 0.825, followed by r1 at sqrt(0.99) = 0.995 and r0 at sqrt(1.83) = 1.353."""


class HandWorkedCase(AnalyticCase):
    """The fixture of :class:`TestHandWorked`: the hand-worked emulator, its training data and
    the fit over chosen columns."""

    def setUp(self):
        super().setUp()
        self.emulator = FakeEmulator(
            self.inputs,
            [C0, C1, C2, C3, C4],
            lambda x: np.tile([1.0, 2.5, 3.0, 0.0, 0.0], (x.shape[0], 1)),
            [0.05, 0.04, 0.10, 0.1, 0.1],
            [0.01, 0.0, 0.05, 0.0, 0.0],
            unsupported=[C4],
        )
        self.training = training(self.inputs, HAND_X, HAND_V, [C0, C1, C2, C3, C4])

    def fit_of(self, *columns):
        targets = {"c0": (0.0, 0.1), "c1": (0.5, 0.3), "c2": (2.0, 0.2)}
        targets.update({"c3": (0.0, 0.1), "c4": (0.0, 0.1), "c5": (0.0, 0.1)})
        s = [(c, *targets[c.label]) for c in columns if c.statistic == "s"]
        t = [(c, *targets[c.label]) for c in columns if c.statistic == "t"]
        statistics = [entry for entry in (("s", 0.2, s), ("t", 0.0, t)) if entry[2]]
        return fit(self.spec, statistics)


def disc_mean(x: np.ndarray) -> np.ndarray:
    """Two equal columns, 1 + 2 r^2 / R^2 with r the distance from (0.5, 0.5) in (u_Alpha,
    u_Gamma): with z = 0 and a total variance of 1, I < 3 exactly inside the disc of radius R."""
    r2 = (x[:, 0] - 0.5) ** 2 + (x[:, 1] - 0.5) ** 2
    value = 1.0 + 2.0 * r2 / RADIUS**2
    return np.column_stack([value, value])


def wide_fit() -> dict:
    """cli_fit's columns with sigma_disc 100 for both statistics: every I is below 0.01, so the
    whole box is non-implausible."""
    return fit_raw(
        fit_statistic(
            "mf",
            {"kind": "table_linear", "column": "sigma_phi"},
            {"centres": [9.05, 9.15, 9.25]},
            sigma_disc=100,
        ),
        fit_statistic("frac", ASSUMED, {"snapshots": [4, 3]}, sigma_disc=100),
    )


class RegionCommandCase(CommandCase):
    """The :class:`CommandCase` store, an emulator fitted on set a, and the region command."""

    def setUp(self):
        super().setUp()
        self.emulator_id = self.fitted()
        self.wide_path = self.write(wide_fit(), "wide.yaml")

    def region(self, *arguments, fit=None):
        stdout, stderr = io.StringIO(), io.StringIO()
        argv = ["region", "--spec", str(self.spec_path), "--fit", str(fit or self.fit_path)]
        argv += ["--emulator", self.emulator_id, "--substeps", "20", "--n", "256", *arguments]
        with mock.patch.object(cli, "REPO_ROOT", self.root):
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                status = cli.main(argv)
        return status, stdout.getvalue(), stderr.getvalue()

    def region_files(self):
        return sorted((self.store / REGIONS).glob(f"*/{REGION_JSON}"))


class Refused(ValueError):
    """The error class the shared readers are given in the reader tables (in test_region and
    test_posterior), to show they raise the caller's."""


UNREADABLE = object()
"""A reader-table row's result: a directory where its file should be, so reading it fails."""


def write_row(path: Path, document: dict, result) -> None:
    """Write a reader-table row's file: the bytes the row returned, a directory (``UNREADABLE``),
    or else the document as JSON."""
    if result is UNREADABLE:
        path.mkdir()
    elif isinstance(result, bytes):
        path.write_bytes(result)
    else:
        path.write_text(json.dumps(document, indent=2) + "\n")
