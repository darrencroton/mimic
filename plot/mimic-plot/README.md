# Mimic Plotting Tool

A centralized plotting tool for the Mimic physics-agnostic galaxy evolution framework. This is the detailed plotting manual; for the basic plotting workflow in context, see the [User Guide](../../docs/USER-GUIDE.md#plotting).

## Table of Contents

1. [Overview](#overview)
2. [Setup and Requirements](#setup-and-requirements)
3. [Usage](#usage)
4. [Available Plots](#available-plots)
5. [Working with Units](#working-with-units)
6. [Adding New Plot Types](#adding-new-plot-types)
7. [Extending Another Package's Figures](#extending-another-packages-figures)
8. [Testing](#testing)
9. [Shared Helpers](#shared-helpers)
10. [Architecture](#architecture)
11. [Documentation Directory](#documentation-directory)
12. [License](#license)

## Overview

This tool provides a single, comprehensive entry point for generating plots from Mimic halo tracking outputs. It features:

- A centralized `mimic-plot.py` script that handles command-line arguments, parameter parsing, and plot management
- Self-contained figure modules in the active model package, such as `models/<MODEL>/plots/figures/`, each implementing a specific plot type
- Support for both snapshot plots (single snapshots) and evolution plots (across multiple snapshots)
- Integration with Mimic parameter files for consistent configuration
- Customizable output formatting and figure selection
- Consistent styling and formatting across all plot types
- Robust error handling and fallback mechanisms

## Setup and Requirements

### Quick Setup

If you used the main Mimic setup script (`../../scripts/first_run.sh`), the Python environment is already configured. Activate it before running plots:

```bash
# From the main Mimic directory
source mimic_venv/bin/activate
cd plot/mimic-plot
python mimic-plot.py --param-file=../../models/sage16/input/sage16_mini-millennium.yaml
```

### Manual Setup

Plotting needs Python 3.12 (the version Mimic is tested on) with the packages pinned in the main `requirements.txt` (NumPy, Matplotlib, tqdm, h5py, PyYAML, and SciPy for two `sage26` figures); a LaTeX installation is optional, for text rendering in plots. Install them from the main Mimic directory:

```bash
# From the main Mimic directory
python3.12 -m venv mimic_venv
source mimic_venv/bin/activate
pip install -r requirements.txt
cd plot/mimic-plot
```

Verify the environment:

```bash
python -c "import numpy, matplotlib, tqdm, h5py, yaml, scipy; print('All plotting packages available')"
```

## Usage

### Basic Usage

When generating output, build Mimic with the `MODEL` and `SIMULATION` named by the run file. Plotting existing output needs no build: the figure registry is loaded from the run file's model. Binary outputs must be kept with their run `metadata/` directory because `mimic-plot` reads `metadata/output_schema.json`.

```bash
# Activate virtual environment (if using one)
source ../../mimic_venv/bin/activate

# Generate both snapshot and evolution plots (default behavior)
python mimic-plot.py --param-file=/path/to/mimic_params.yaml

# Generate specific plots from both types
python mimic-plot.py --param-file=/path/to/mimic_params.yaml --plots=halo_mass_function,hmf_evolution

# Generate every plot except the named ones
python mimic-plot.py --param-file=/path/to/mimic_params.yaml --exclude=baryon_fraction

# Generate only snapshot plots
python mimic-plot.py --param-file=/path/to/mimic_params.yaml --snapshot-plots

# Generate only evolution plots
python mimic-plot.py --param-file=/path/to/mimic_params.yaml --evolution-plots

# Specify file range and output options
python mimic-plot.py --param-file=/path/to/mimic_params.yaml --first-file=0 --last-file=7 --output-dir=my_plots --format=.pdf

# Deactivate virtual environment when done
deactivate
```

### Command-Line Options

```text
--param-file=<file>    Mimic parameter file (required)
--first-file=<num>     First file to read [default: the configured first file]
--last-file=<num>      Last file to read [default: use LastFile from param file]
--snapshot=<num>       Snapshot to plot; also the only evolution snapshot unless
                       --all-snapshots is given
--all-snapshots        Use all available snapshots for evolution plots
--evolution-plots      Generate evolution plots only
--snapshot-plots       Generate snapshot plots only
--output-dir=<dir>     Output directory for plots [default: <OutputDir>/plots]
--format=<format>      Output format (.png, .pdf) [default: .png]
--plots=<list>         Comma-separated list of plots to generate [default: all]
--exclude=<list>       Comma-separated list of plots to leave out, applied after --plots
                       (both options reject names the model does not register)
--use-tex              Use LaTeX for text rendering (not recommended)
--verbose, -v          Show detailed output including skipped plots
--quiet, -q            Show minimal output
--input-format=<fmt>   Input data format: 'mimic' (default) or 'sage-hdf5'.
                       See "Plotting native SAGE output" below.
--help                 Show this help message
```

### Plotting native SAGE output

For debugging the Mimic SAGE module port it is useful to run the same
plots over native [sage-model](https://github.com/sage-home/sage-model)
HDF5 output. Pass `--input-format=sage-hdf5` and point `output_directory`
in your Mimic YAML parameter file at the SAGE output directory:

```bash
python mimic-plot.py --param-file=sage.yaml --input-format=sage-hdf5
```

The SAGE-native reader (`sage_native_hdf5.py`) is an isolated add-on. It maps SAGE field names to Mimic field names (e.g. `IntraClusterStars` → `ICS`, `EjectedMass` → `EjectedGas`), reconstructs `Pos`/`Vel`/`Spin` from the per-component datasets SAGE writes, and combines `SfrDisk + SfrBulge` into Mimic's `StarFormationRate`. SAGE's two-dimensional per-snapshot datasets are read into the Mimic field of the same name when their width matches the field's and refused with `SageNativeWidthError` otherwise; `mimic-plot` prints that error's message (it names the field and both widths) and exits with status 1, at both the snapshot and the evolution stage, rather than reporting no data. The reader needs the Mimic `metadata/output_schema.json` beside the SAGE output (it loads the schema from `output_directory`), and checks each history-array width against that schema. Mimic-only fields that SAGE does not export remain zero-filled and the standard validation helpers automatically skip plots that need them. To remove SAGE-native support, delete `sage_native_hdf5.py` and the `>>> SAGE-NATIVE-HDF5 >>>` ... `<<< SAGE-NATIVE-HDF5 <<<` blocks in `mimic-plot.py`.

**Note:** By default, both snapshot and evolution plots are generated if neither `--evolution-plots` nor `--snapshot-plots` is specified. The evolution stage returns at once, reading no snapshots, when no registered evolution figure is selected (a model registry with no evolution figures, or `--plots` naming only snapshot figures). Snapshot figures receive `metadata["redshift"]`, the redshift of the plotted snapshot from the run's `a_list`, as evolution figures do.

**Run settings:** The box size, particle mass, cosmology and `input:` keys (`simulation_dir`, `snapshot_list_file`, the file range) come from the simulation package, or the file `simulation.config` names, and then from the run file, key by key, as in Mimic. `simulation.box_size` is read in `Mpc/h` with `h_convention: carried` (the default) only. A relative input path or `output_directory` is taken from the working directory when it exists there, otherwise from the repository root.

**Failures:** A figure that raises an error is reported on stderr, even with `--quiet`, and named on the summary's `Failed plots` line; the other figures are still drawn and the exit status is 1. A binary output partition that is empty, cut short or unreadable ends the run with exit status 1.

### Output Verbosity

The tool supports three verbosity levels:

- **Normal** (default): Shows standard progress messages and created plots
- **Verbose** (`--verbose` or `-v`): Shows detailed information including data loading progress, validation details, and a SKIPPED PLOTS section with reasons for any skipped plots
- **Quiet** (`--quiet` or `-q`): Suppresses progress detail; the title, parameter file, a progress line and the final summary are still shown

### Rendering Backend

Figures are rendered with matplotlib's display-free Agg backend, so the tool needs no display: headless nodes work, and macOS does not start its GUI backend. `--format` still selects the file type. Set `MPLBACKEND` to use a different backend.

## Available Plots

The plot registry is model-specific: it lives in the active model package at `models/<MODEL>/plots/figures/__init__.py`, which is the source of truth for registered plot names. The lists below summarise the shipped sage16 registry (18 snapshot plots and 4 evolution plots); the sage26 package registers 31 snapshot plots and 18 evolution plots (the sage16 figures, figures that correspond to figures of SAGE26's plotting scripts and one figure of its own, `star_formation_history`, listed in its README's *Plots* section); the sage16rate package uses sage16's registry and the sage26rate package sage26's ([Extending Another Package's Figures](#extending-another-packages-figures)); the sham package registers 9 snapshot plots and no evolution plots (`halo_mass_function`, `spin_distribution`, `velocity_distribution`, `spatial_distribution`, and the SHAM figures `stellar_mass_function`, `black_hole_mass_function`, `sham_stellar_halo_relation`, `sham_satellite_fraction` and `sham_correlation_function`), and the hod package registers 5 snapshot plots and no evolution plots (`halo_mass_function`, `spatial_distribution`, and the HOD figures `hod_occupation`, `hod_satellite_profile` and `hod_correlation_function`).

### Snapshot Plots (Single Redshift)

**Halo Property Plots** (need no physics modules; the `halos-only` registry carries all of them except `halo_occupation`):
- `halo_mass_function`: Halo mass function showing abundance vs. mass
- `halo_occupation`: Halo occupation distribution (registered by `sage16`, `sage16rate`, `sage26` and `sage26rate` only)
- `spin_distribution`: Distribution of halo spin parameters
- `velocity_distribution`: Distribution of halo velocities
- `spatial_distribution`: Spatial distribution of halos in simulation volume

**Galaxy Physics Plots** (require physics modules):
- `stellar_mass_function`: Stellar mass function
- `cold_gas_function`: Cold gas mass function
- `baryon_fraction`: Baryon fraction as function of halo mass
- `baryonic_mass_function`: Baryonic mass function
- `gas_mass_function`: Gas mass function
- `baryonic_tully_fisher`: Baryonic Tully-Fisher relation
- `specific_sfr`: Specific star formation rate distribution
- `black_hole_bulge_relation`: Black hole mass vs. bulge mass relation
- `gas_fraction`: Gas fraction as function of stellar mass
- `metallicity`: Metallicity distribution
- `bulge_mass_fraction`: Bulge-to-total mass ratio
- `quiescent_fraction`: Quiescent galaxy fraction
- `mass_reservoir_scatter`: Scatter in mass reservoirs

### Evolution Plots (Multiple Redshifts)

**Halo Property Evolution**:
- `hmf_evolution`: Evolution of halo mass function across cosmic time

**Galaxy Physics Evolution** (require physics modules):
- `smf_evolution`: Stellar mass function evolution
- `sfr_density_evolution`: Star formation rate density evolution
- `stellar_mass_density_evolution`: Stellar mass density evolution

## Working with Units

All Mimic output properties include unit metadata for reproducible science. Units are stored in code units internally, with output unit labels generated from property metadata and exposed through HDF5 `FieldMetadata` or the run-local `metadata/output_schema.json`.

### Accessing Unit Information

**From binary output schema**:
```python
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, "/path/to/mimic/plot/mimic-plot")
from output_schema import descriptions_from_schema, dtype_from_schema, units_from_schema

output_file = Path("model_z0.000_0")
schema = json.loads((output_file.parent / "metadata" / "output_schema.json").read_text())
units = units_from_schema(schema)
descriptions = descriptions_from_schema(schema)  # {field: human-readable description}
print(f"Mvir is in: {units['Mvir']}")  # "1e10 Msun/h"
print(f"dT is in: {units['dT']}")      # "Myr/h"
print(f"Rvir is in: {units['Rvir']}")  # "Mpc/h"
print(f"Mvir: {descriptions['Mvir']}")  # human-readable field description

with output_file.open("rb") as handle:
    ntrees = np.fromfile(handle, dtype=np.int32, count=1)[0]
    ngalaxies = np.fromfile(handle, dtype=np.int32, count=1)[0]
    np.fromfile(handle, dtype=np.int32, count=ntrees)  # halos per tree
    halos = np.fromfile(handle, dtype=dtype_from_schema(schema, binary=True), count=ngalaxies)
masses_code_units = halos['Mvir']  # In 10^10 Msun/h
print(f"Mvir range: {masses_code_units.min():.2e} to {masses_code_units.max():.2e} {units['Mvir']}")
```

**From HDF5 files directly** (self-documenting output):
```python
import h5py

with h5py.File('model_000.hdf5', 'r') as f:
    # Read FieldMetadata dataset (recommended) - written once per file
    metadata = f['RunProperties/FieldMetadata'][:]

    # Convert to dictionary for easy lookup
    units_dict = {row['field_name'].decode(): row['units'].decode()
                  for row in metadata}

    print(f"Mvir units: {units_dict['Mvir']}")

    # FieldMetadata also includes descriptions for each property
    for row in metadata[:5]:  # First 5 properties
        field = row['field_name'].decode()
        units = row['units'].decode()
        desc = row['description'].decode()
        print(f"{field}: {units} - {desc}")

    # Load data with unit awareness
    halos = f['Snap016/Galaxies'][:]
    print(f"Loaded {len(halos)} halos")
    print(f"Mvir is in {units_dict['Mvir']}")
```

### Unit Conventions

Mimic uses a fixed internal reference unit basis and writes output unit labels from generated schema metadata. The active simulation package declares catalog field units in `halo_properties.yaml`; generated reader code converts those values into the internal reference basis. The shipped Millennium-family examples use these common output labels:

- **Mass**: `1e10 Msun/h` (10^10 solar masses with Hubble parameter)
- **Length**: `Mpc/h` (megaparsecs comoving with Hubble parameter)
- **Velocity**: `km/s` (kilometers per second)
- **Time**: `Myr/h` or `Gyr/h` (megayears or gigayears for output)

The `/h` notation means the value includes the Hubble parameter (h = H0 / 100 km/s/Mpc). Divide by `h` to remove that factor. A length in comoving `Mpc/h` then becomes comoving `Mpc`; multiply by the scale factor for proper `Mpc`. For example:
```python
h = 0.73  # From parameter file
mass_physical_msun = halos['Mvir'] * 1e10 / h  # Convert to physical solar masses
```

Do not assume these labels are universal for every simulation or model package. Treat HDF5 `FieldMetadata` or `metadata/output_schema.json` as the source of truth for a completed run; `output_schema.py` exposes helpers for reading field labels (`units_from_schema`) and converting masses to physical solar masses (`mass_to_msun`).

## Adding New Plot Types

To add a new plot type, follow these steps:

1. **Create a new Python module** in the active model package's `plots/figures/` directory (e.g. `models/sage16/plots/figures/new_plot_type.py`) with a descriptive name

2. **Implement the plot function** with the appropriate signature and automatic validation:

   For snapshot plots:
   ```python
   import numpy as np
   from output_utils import (
       check_field_has_values,
       check_required_fields,
       save_and_close_figure,
       setup_figure,
       validate_filtered_data,
       warn,
   )

   def plot(galaxies, volume, metadata, params, output_dir="plots", output_format=".png", verbose=False):
       """
       Create your new plot type.

       Args:
           galaxies: Galaxy data as a numpy recarray
           volume: Simulation volume in (Mpc/h)^3
           metadata: Dictionary with additional metadata
           params: Dictionary with Mimic parameters
           output_dir: Output directory for the plot
           output_format: File format for the output
           verbose: Whether to print verbose output

       Returns:
           Tuple of (plot_path, skip_message):
               - plot_path (str or None): Path to saved plot file if successful
               - skip_message (str or None): Reason for skipping if validation failed
       """
       # 1. Check required fields
       success, optional, msg = check_required_fields(
           galaxies,
           required_fields=['SomeField'],
           plot_name='Your Plot Name'
       )
       if not success:
           return None, f"Required fields missing: {msg}"

       # 2. Field-level validation (automatic check for all-zero fields)
       has_values, count, msg = check_field_has_values(
           galaxies.SomeField, 'SomeField', threshold=0.0
       )
       if not has_values:
           return None, f"Field validation failed: {msg}"

       # 3. Filter data
       w = np.where(galaxies.SomeField > 0.0)[0]

       # 4. Filter-level validation (automatic check for empty results)
       is_valid, skip_msg = validate_filtered_data(w, "Your Plot Name", verbose)
       if not is_valid:
           return None, skip_msg

       # 5. NOW create the figure (only after validation passes)
       fig, ax = setup_figure()

       # 6. Your plotting code here...

       # 7. Save and return tuple
       plot_path = save_and_close_figure(fig, output_dir, "PlotFileName", output_format, verbose)
       return plot_path, None
   ```

   For evolution plots:
   ```python
   import numpy as np
   from output_utils import (
       check_field_has_values_any_snapshot,
       check_required_fields,
       save_and_close_figure,
       setup_figure,
       validate_evolution_snapshot,
       warn,
   )

   def plot(snapshots, params, output_dir="plots", output_format=".png", verbose=False):
       """
       Create your new evolution plot type.

       Args:
           snapshots: Dictionary mapping snapshot numbers to tuples of (galaxies, volume, metadata)
           params: Dictionary with Mimic parameters
           output_dir: Output directory for the plot
           output_format: File format for the output
           verbose: Whether to print verbose output

       Returns:
           Tuple of (plot_path, skip_message):
               - plot_path (str or None): Path to saved plot file if successful
               - skip_message (str or None): Reason for skipping if validation failed
       """
       # 1. Check if we have snapshots
       if len(snapshots) == 0:
           return None, "No snapshot data available"

       # 2. Validate using first snapshot as sample
       first_snap = next(iter(snapshots.values()))
       galaxies_sample = first_snap[0]

       success, optional, msg = check_required_fields(
           galaxies_sample,
           required_fields=['SomeField'],
           plot_name='Your Evolution Plot'
       )
       if not success:
           return None, f"Required fields missing: {msg}"

       # 3. Field-level validation: the field may be empty at some epochs, not all
       has_values, msg = check_field_has_values_any_snapshot(snapshots, 'SomeField')
       if not has_values:
           return None, f"Field validation failed: {msg}"

       # 4. Create figure AFTER validation
       fig, ax = setup_figure()

       # 5. Loop through snapshots
       for snap, (galaxies, volume, metadata) in snapshots.items():
           redshift = metadata['redshift']

           # Filter data
           w = np.where(galaxies.SomeField > 0.0)[0]

           # Validate this snapshot (skip if no data)
           is_valid, skip_msg = validate_evolution_snapshot(w, redshift, "Your Plot", verbose)
           if not is_valid:
               continue  # Skip this snapshot, continue with others

           # Plot this snapshot...

       # 6. Save and return tuple
       plot_path = save_and_close_figure(fig, output_dir, "PlotFileName", output_format, verbose)
       return plot_path, None
   ```

3. **Use consistent styling** by importing and using helper functions from the `figures` package:
   ```python
   from figures import setup_plot_fonts, setup_legend, AXIS_LABEL_SIZE
   ```

4. **Automatic validation** - The validation helpers provide three levels of automatic checking:
   - **Property existence**: `check_required_fields()` verifies fields are present
   - **Field-level validation**: `check_field_has_values()` checks for all-zero fields
   - **Filter-level validation**: `validate_filtered_data()` / `validate_evolution_snapshot()` check for empty results

   When validation fails, plots are automatically skipped and reported to the user with clear reasons.

5. **Update the model package's `plots/figures/__init__.py`** to include your new module:
   ```python
   # Add import
   from . import new_plot_type
   
   # Add to the appropriate list
   SNAPSHOT_PLOTS.append('new_plot_type')
   # or
   EVOLUTION_PLOTS.append('new_plot_type')
   
   # Add to the mapping
   PLOT_FUNCS['new_plot_type'] = new_plot_type.plot
   ```

If the active plot profile lists `plots.snapshot` or `plots.evolution`, add `new_plot_type` to that list too, or the figure is not run.

6. **Test your plot** with the central script:
   ```bash
   # Activate environment first
   source ../../mimic_venv/bin/activate
   python mimic-plot.py --param-file=params.yaml --plots=new_plot_type --verbose
   ```

### Example Implementation

Here's a complete example of a new plot module with automatic validation:

```python
#!/usr/bin/env python

"""
Mimic Example Plot

This module generates an example plot from Mimic halo data.
"""

import numpy as np
from figures import setup_plot_fonts, setup_legend, AXIS_LABEL_SIZE
from output_utils import (
    check_field_has_values,
    check_required_fields,
    save_and_close_figure,
    setup_figure,
    validate_filtered_data,
    warn,
)

def plot(galaxies, volume, metadata, params, output_dir="plots", output_format=".png", verbose=False):
    """
    Create an example plot.

    Args:
        galaxies: Galaxy data as a numpy recarray
        volume: Simulation volume in (Mpc/h)^3
        metadata: Dictionary with additional metadata
        params: Dictionary with Mimic parameters
        output_dir: Output directory for the plot
        output_format: File format for the output
        verbose: Whether to print verbose output

    Returns:
        Tuple of (plot_path, skip_message):
            - plot_path (str or None): Path to saved plot file if successful
            - skip_message (str or None): Reason for skipping if validation failed
    """
    # Check required fields
    success, optional, msg = check_required_fields(
        galaxies,
        required_fields=['Mvir'],
        plot_name='Example Plot'
    )
    if not success:
        return None, f"Required fields missing: {msg}"

    # Field-level validation
    has_mvir, count, msg = check_field_has_values(
        galaxies.Mvir, 'Mvir', threshold=0.0
    )
    if not has_mvir:
        return None, f"Field validation failed: {msg}"

    # Filter data
    w = np.where((galaxies.Type == 0) & (galaxies.Mvir > 0.0))[0]

    # Filter-level validation
    is_valid, skip_msg = validate_filtered_data(w, "Example Plot", verbose)
    if not is_valid:
        return None, skip_msg

    # NOW create the figure (only after validation passes)
    fig, ax = setup_figure()

    # Apply consistent font settings
    setup_plot_fonts(ax)

    # Your plotting code here...
    mass = np.log10(galaxies.Mvir[w] * 1.0e10 / metadata["hubble_h"])
    ax.hist(mass, bins=50)
    ax.set_xlabel(r"log$_{10}$(M$_{vir}$ / M$_{\odot}$)", fontsize=AXIS_LABEL_SIZE)
    ax.set_ylabel("Count", fontsize=AXIS_LABEL_SIZE)

    # Save and return tuple
    plot_path = save_and_close_figure(fig, output_dir, "ExamplePlot", output_format, verbose)
    return plot_path, None
```

## Extending Another Package's Figures

A model package built from another can use that package's figures without copying them. It names the package in `models/<MODEL>/plots/figures.yaml`, whose one key is `extends`:

```yaml
extends: sage26
```

- The registry and the helpers (`figures/__init__.py`) are those of the package named, so both packages register the same figures in the same order.
- A module in the declaring package's own `plots/figures/` replaces the module of the same name. Keep only the modules that differ, and no `__init__.py`: the registry of the package named is the one read, and a registry beside `figures.yaml` is refused.
- One level only: the package named must hold its own figures, not extend another's.
- An unknown key, a missing `extends`, or a name that is the package itself, a package that extends another or a package without figures stops `mimic-plot` with an error that names the file.

The plot profiles are not part of this: each package has its own `plots/profiles/`, and a profile there can inherit one of the other package's with a relative `inherits` entry such as `../../../sage26/plots/profiles/default.yaml`.

The engine requires every field a figure needs in the run's output and skips the figure otherwise, so the declaring package must declare those fields as output properties. Its plot tests check that (`models/sage16rate/plots/tests/` and `models/sage26rate/plots/tests/`).

## Testing

The plotting system includes comprehensive tests to ensure reliability and correctness.

### Running Tests

```bash
# Activate Python environment first
source ../../mimic_venv/bin/activate

# Run validation helper unit tests
cd tests
python3 test_validation_helpers.py

# Run plotting system integration tests
./test_plotting.sh

# Both from mimic root
cd ../../..
python3 plot/mimic-plot/tests/test_validation_helpers.py
plot/mimic-plot/tests/test_plotting.sh
```

### Test Suite

- **`test_validation_helpers.py`**: Unit tests for plot validation functions (16 tests covering edge cases, thresholds, and error handling)
- **`test_correlation_function.py`**: Unit tests for the real-space correlation-function helpers in `output_utils.py` (grid counts against a brute-force count on uniform, coarse-grid and capped-grid clustered samples, the tile memory bound, uniform-sample `xi`, periodic boundary, small-N guard, input domain) and the figure-support helpers listed under Shared Helpers
- **`test_engine_stages.py`**: Unit tests for the engine's snapshot and evolution stages against a stub registry: an empty or unselected evolution registry returns without reading snapshots or exiting, and snapshot figures receive `metadata["redshift"]`; the snapshot stage likewise returns without reading when no snapshot figure is selected; `--exclude` / `--plots` selection (composition, rejection of unknown plot names), a figure that raises, `--snapshot 0` and a partition that cannot be read
- **`test_figure_package.py`**: Unit tests for loading a package's figures: its own, those of a package it extends with a module replaced, and each invalid `figures.yaml`
- **`test_figure_helpers.py`**: Unit tests for the physics helpers in the hod and sham figure packages (the occupation `law()`, `host_lookup()`, the unmatched-satellite count, `nfw_enclosed_fraction()`), the target line of the SHAM stellar and black hole mass functions (Schechter and table), the skip without black holes, the bins over the displayed range, malformed tables, and that the stellar figure's model shows in every populated bin
- **`test_run_file_parsing.py`**: Unit tests for reading a YAML run file: every run file the `sham` package ships is read, `model.seed_all_subhalos` included, an unknown `model` key is refused, a whole number with leading zeros is read in decimal, a run file's `simulation` and `input` keys override the package's, numbers written without a dot are read as numbers, and paths are resolved as Mimic resolves them
- **`test_plotting.sh`**: Integration tests for the plotting pipeline (16 tests: five `mimic-plot.py` invocations with different command-line options and plot types, which need real output from a prior run of the default model, then the standalone Python unit-test files above and the SAGE-native reader, profile inheritance, redshift mapper, scatter and binning helper, and chunked-consumer suites)

## Shared Helpers

`output_utils.py` also provides model-neutral clustering helpers, numpy only, used by the `hod_correlation_function` and `sham_correlation_function` figures:

- `periodic_pair_counts(positions, box_size, r_edges)`: pair counts per separation bin in a periodic cubic box, by a cell grid with the minimum-image convention; each pair is counted once and self-pairs are excluded. Separations are evaluated in tiles of at most one million pairs, whose temporaries peak at about 24 MB.
- `correlation_function(positions, box_size, r_edges)`: returns `(xi, xi_err, dd, rr)` with `xi = DD / RR - 1` and the analytic random term `RR = N (N - 1) / 2 * V_shell / box_size^3`; `xi_err = sqrt(DD) / RR` is the Poisson error on the pair counts.
- `wrap_into_box(positions, box_size)`: float64 copy of the coordinates wrapped into `[0, box_size)`, a coordinate at `box_size` becoming 0.
- `require_full_box(volume, box_size)`: `None` when the whole periodic box was read, otherwise the skip message a figure returns (the analytic random term needs the whole box).
- `log_radial_edges(r_min, r_max, bins_per_dex)`: logarithmic separation bin edges; raises `ValueError` unless `0 < r_min < r_max`.
- `xi_series(positions, box_size, edges)`: wraps the positions, runs `correlation_function()` and returns `(shown, n_hidden, xi, xi_err, dd)`, where `shown` marks the bins with pairs and `xi > 0` that a logarithmic axis can draw and `n_hidden` counts the bins with pairs but `xi <= 0`.
- `read_module_parameters(params, names)`: reads runtime-module parameters from `params["EnabledModules"]["parameters"]` and returns `(values, missing)`, the floats found and the names absent or non-numeric.

Inputs to the clustering helpers are validated with `ValueError`: finite `(N, 3)` coordinates inside `[0, box_size)`, `box_size > 0`, and strictly increasing non-negative `r_edges` with `r_edges[-1] <= box_size / 2`. With fewer than two points the counts are zero and `xi` is NaN (`xi_err` zero).

## Architecture

The plotting system is organized around these key components:

1. **Master Script (`mimic-plot.py`)**: The central entry point that handles:
   - Command-line argument parsing
   - Parameter file reading
   - Data loading
   - Figure generation coordination
   - Plot profile loading, with inherited profiles resolved relative to the profile file that declares them

2. **Snapshot-Redshift Mapper**: Handles mapping between snapshot numbers and redshifts

3. **Figure Modules**: Self-contained modules in the `figures/` directory:
   - Each implements a specific plot type
   - All have consistent interfaces
   - Can be easily extended with new types

## Documentation Directory

- [README.md](../../README.md): project overview and shortest path to a first result
- [docs/VISION.md](../../docs/VISION.md): architectural principles and design boundaries
- [docs/USER-GUIDE.md](../../docs/USER-GUIDE.md): installation, run configuration, output analysis, plotting, and troubleshooting
- [docs/DEVELOPER-GUIDE.md](../../docs/DEVELOPER-GUIDE.md): extending models, modules, simulations, properties, tests, and generated metadata
- [docs/STYLE-GUIDE.md](../../docs/STYLE-GUIDE.md): naming, comments, documentation, metadata, tests, and review conventions
- [tests/README.md](../../tests/README.md): test-suite quick reference
- `models/<model>/README.md`: model-package science scope, module pipeline, parameters, plots, and references
- `simulations/<simulation>/README.md`: simulation-package data, units, snapshot lists, and maintenance notes

## License

This tool is part of the Mimic physics-agnostic galaxy evolution framework. Please see the main Mimic license for details.
