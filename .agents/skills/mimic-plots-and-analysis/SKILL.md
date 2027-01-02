---
name: mimic-plots-and-analysis
description: Mimic's plotting system and output analysis. Load when a task involves mimic-plot.py or its flags, files under plot/mimic-plot or model package plot directories (figures, profiles), adding or modifying a diagnostic figure, plot profiles and axis limits (inherits, axes, xmin/xmax), skipped plots or missing plots, plot tests (test_plotting.sh), reading galaxy output for analysis (output_schema.py, hdf5_reader), plotting native SAGE output for comparison (--input-format=sage-hdf5), observational data overlays, or "make a plot of X from a Mimic run".
---

# Mimic Plots and Analysis

The plotting engine lives in `plot/mimic-plot/` and is model-agnostic; the figures are model-local Python modules under `models/<model>/plots/figures/`, selected and styled by a stack of profile YAMLs. Figures do not read run output files — the engine hands every figure the same NumPy recarray regardless of output format; a figure does read the inputs it draws against, such as an observational table or, for `sham`'s mass functions, the run's target table. This skill covers running, extending, and debugging that system. `plot/mimic-plot/hdf5_reader.py` and `output_schema.py` are also imported by the bench (`bench/mimic-bench/`), which reads run output through them: a change to either, or to the output schema they read, needs `make tests-bench` as well as the plot suite.

## When to use / when NOT to use

Use for: plot generation, figure authoring, profile/axis configuration, skipped-plot diagnosis, plot tests, programmatic output reading for analysis.

Do NOT use for:
- What a plot means scientifically and which physics moves it — see the `mimic-sam-reference` skill (and its references/diagnostics-interpretation.md).
- Producing the run itself — see the `mimic-run-and-operate` skill.
- Claiming scientific results from plots — plots are downstream evidence; see the `mimic-scientific-method` skill (numbers before claims).
- Property/schema changes that add plottable fields — see the `mimic-properties` skill.

## First actions

1. `source mimic_venv/bin/activate` — every plotting command needs the venv.
2. Read `model.name`, `simulation.name`, `output.output_directory`, `output.output_filename`, and `output.output_format` from the parameter file. Confirm the run output was produced by the same model/simulation pair and that `<output_dir>/metadata/output_schema.json` exists.
3. Confirm the data files exist before plotting: HDF5 runs need `<output_dir>/<base>.hdf5` and/or `<output_dir>/<base>_*.hdf5`; binary runs need `<output_dir>/<base>_z*_*`. If output is absent, load `mimic-run-and-operate` and produce the run first.
4. Baseline invocation, always with `--verbose` when anything is unclear (skips are silent without it):

```bash
python plot/mimic-plot/mimic-plot.py \
  --param-file=models/sage16/input/sage16_mini-millennium.yaml --verbose
```

5. Before editing a figure, read `models/<model>/plots/figures/__init__.py` (the registry) and one existing figure of the same kind (snapshot: `stellar_mass_function.py` is the reference implementation).

## 1. Running the engine

`plot/mimic-plot/mimic-plot.py` flags (verified against `parse_arguments`): `--param-file` (required), `--first-file`/`--last-file` (override the run file), `--snapshot=<n>` (one snapshot), `--all-snapshots`, `--snapshot-plots` / `--evolution-plots` (each alone restricts to that kind; neither = both), `--output-dir` (default `<OutputDir>/plots`), `--format` (default `.png`), `--plots=name1,name2` (default all), `--exclude=name1,name2` (removed from the `--plots` candidate set, so it composes with it and applies to both stages; both flags fatally reject names missing from the model registry, and the COMPLETE summary lists excluded plots apart from skipped ones), `--use-tex`, `--verbose`/`-v`, `--quiet`/`-q` (mutually exclusive), `--input-format={mimic,sage-hdf5}`.

`--input-format=sage-hdf5` reads native sage-model HDF5 output for side-by-side comparison: it maps SAGE names to Mimic's (`EjectedMass→EjectedGas`, `IntraClusterStars→ICS`, etc.), rebuilds Pos/Vel/Spin vectors, sums `SfrDisk+SfrBulge→StarFormationRate`, and zero-fills Mimic-only fields (which then trigger normal skip logic). A two-dimensional SAGE dataset whose width differs from the Mimic per-snapshot array field's is refused with `SageNativeWidthError`; `mimic-plot` prints its message (the field and both widths) and exits 1, at the snapshot stage and at the evolution stage, rather than skipping the plots as having no data.

**Run settings.** `MimicParameters` takes box size, particle mass, cosmology and the `input:` keys from the simulation package (or the `simulation.config` file) and then the run file, key by key, as `src/core/read_parameter_file.c` does; a new run-file key that changes what a figure computes must be read there too. `simulation.box_size` with units other than `Mpc/h` is refused.

## 2. The model-local figure registry

`models/<model>/plots/figures/__init__.py` exports four structures the engine imports (plus shared styling helpers `setup_plot_fonts`, `setup_legend`, label getters, and `check_required_properties`):

- `SNAPSHOT_PLOTS` / `EVOLUTION_PLOTS` — ordered name lists (sage16 ships 18 + 4; sage26 31 + 18; hod 5 + 0; sham 9 + 0; halos-only 4 + 1, halo-diagnostics only by design; the shipped hod and sham registries list no evolution figures: each registers snapshot figures only).
- `PLOT_REQUIREMENTS` — dict name → required galaxy fields (`[]` = always available). This is the gate that makes physics-free runs skip galaxy plots cleanly.
- `PLOT_FUNCS` — dict name → the figure module's `plot` callable.

**Extending another package's figures.** A package with `plots/figures.yaml` (one key, `extends: <package>`) has no registry of its own: `plot/mimic-plot/figure_package.py`, which the engine and the test harness both call, builds `figures` from the named package's `__init__.py`, and a module in the declaring package's `plots/figures/` replaces its namesake. `sage16rate` extends `sage16`; `sage26rate` extends `sage26` and keeps five modules. One level only; an invalid file is a fatal error. A figure changed or added in the parent therefore changes in the extending package too: run both packages' plot tests, and check whether the extending package keeps its own copy of the module.

## 3. The profile stack (what plots run, with which axes)

Profiles merge in this order, later wins (verified in `configure_plot_profile`):

1. `plot/mimic-plot/profiles/default.yaml` (global base; empty lists)
2. `models/<M>/plots/profiles/default.yaml` (model's full plot list)
3. `simulations/<S>/plot_profile.yaml` (simulation-level defaults, if present)
4. `models/<M>/plots/profiles/<SimulationName>_plot_profile.yaml` (model+simulation match)
5. Run-file `plotting.profile` (repo-relative path; optional extra override)
6. Inline plotting overrides in a plotting-only parameter file: any extra keys under `plotting:` besides `profile` are copied by `mimic-plot.py` into its internal `PlottingOverrides` dict and merged as the most specific layer. The C executable only accepts `plotting.profile` and will reject extra `plotting:` keys, so do not add inline overrides to a run file you also pass to `./mimic`; validate plotting-only files with `mimic-plot.py --verbose`.

`inherits:` entries inside a profile resolve relative to the declaring file's directory (so package profiles inherit `default.yaml` by local name); inheritance cycles raise an error; diamonds are allowed. The active profile's `plots.snapshot`/`plots.evolution` lists intersect with the registry — a registered figure absent from the profile does not run, even when named via `--plots`.

**Axis keys — one convention, one exception.** `get_profile_axes()` (`plot/mimic-plot/output_utils.py`) reads scalar keys `xmin`/`xmax`/`ymin`/`ymax` under `axes.<plot>` (with `ymin`/`ymax` interpreted as log10 values when the figure passes `log_y=True`). Use these for every figure except one: `spatial_distribution.py` does not call `get_profile_axes()` — it reads `axes.spatial_distribution.xlim`/`.ylim` (list form) directly inline, and that is the only plot key where `xlim`/`ylim` has any effect. Writing `xlim`/`ylim` under any other plot key is silently ignored — the figure falls back to its hard-coded default window with no error.

## 4. The figure contract

One Python module per figure in `models/<model>/plots/figures/`. Signatures:

```python
# snapshot figure
def plot(galaxies, volume, metadata, params, output_dir="plots", output_format=".png",
         verbose=False):
    ...
    return plot_path, None          # exactly one of (path, skip_message) is non-None

# evolution figure: snapshots = {snap_num: (galaxies, volume, metadata)}
def plot(snapshots, params, output_dir="plots", output_format=".png", verbose=False):
```

`galaxies` is a NumPy recarray (same shape from binary, HDF5, and sage-native readers — figures are format-agnostic); `volume` is (Mpc/h)³ already scaled by the file fraction processed; `metadata` carries `hubble_h`, `box_size`, `redshift`, `schema_units`. Masses arrive in code units (`1e10 Msun/h`); figures convert (`* 1.0e10 / hubble_h`) at plot time.

Validation-first pattern (the house style — see `stellar_mass_function.py`): `check_required_fields` → `check_field_has_values` → filter → `validate_filtered_data` (or `validate_evolution_snapshot` per snapshot) → only then `setup_figure()` → draw → `save_and_close_figure()`. Helpers live in `plot/mimic-plot/output_utils.py` (including `calculate_mass_function` for the standard φ = N/V/Δlog M) and the model `figures` package (fonts, legends, labels). Observational overlays that the bench also uses come from `observations/` (`read_table`, with the h and IMF conversion written at the call site from `observations/mimic_observations.py`, as each table's sidecar states it; see `observations/README.md`); other overlays are still inline arrays in the figure modules.

**A figure draws what its labels say.** Its title, axis labels and legend state the quantity, the selection and the unit, and the code draws exactly that, whatever the plotting script of the model it is modelled on did: a figure never mirrors an upstream script's presentation mistake (a raw mass on a `log10 Z` axis, every Type under a "Centrals" title, an h left in a unit), and only a deliberate physics quirk is mirrored, marked `SAGE parity:`. `sage26`'s figures follow this: `cooling_rate_vs_mvir` draws the stored cooling rate of centrals, in Msun/Gyr, `sfr_vs_halo_accretion_rate` draws the cooling plus cold-stream supply as applied after the reservoir cap and the AGN suppression, and `cgm_fraction_vs_mvir` and `metallicity_evolution` draw what their labels name.

**Binned figures**: derive the bin range from the same `get_profile_axes()` values used for the display axis (not a second hardcoded literal), so a profile override actually reaches the computed line, not just the canvas — see `halo_occupation.py`. Build the bin edges with `make_bin_edges(min, max, width)`, not `np.arange(min, max, width)`: `arange` silently excludes the stop value, dropping up to one bin width of data at the top of the range.

**Sample-flag figures and clustering**: the `hod`- and `sham`-specific figures select the plotted population with the model's flag (`HODGhost == 0`, `ShamGhost == 0`; `SAMPLE_LABEL` in each `figures/__init__.py` carries the wording into those labels) and list the flag in `PLOT_REQUIREMENTS`, except `sham`'s `black_hole_mass_function`, which selects `BlackHoleMassStatus == 1`; the copied halo diagnostics (`halo_mass_function`, `spatial_distribution`, and for `sham` `spin_distribution` and `velocity_distribution`) keep their catalogue selections and do not read the flag. The model-specific figures read run parameters (HOD law, SHAM target) from `params["EnabledModules"]["parameters"]` so the overlaid analytic curve uses exactly the run's values. `hod` figures: `halo_mass_function`, `hod_occupation`, `hod_satellite_profile`, `hod_correlation_function`, `spatial_distribution`; `sham` figures: the four halo diagnostics plus `stellar_mass_function` and `black_hole_mass_function` (the matched masses against the run's target, Schechter or table, evaluated as the module does by the shared `figures/matched_mass_function.py`), `sham_stellar_halo_relation`, `sham_satellite_fraction` and `sham_correlation_function`. Both clustering figures use the one model-neutral helper in `plot/mimic-plot/output_utils.py`: `periodic_pair_counts(positions, box_size, r_edges)` (cell grid, minimum image, numpy only) and `correlation_function(positions, box_size, r_edges)` returning `(xi, xi_err, dd, rr)` with the analytic random term `N (N - 1) / 2 * V_shell / box_size^3`; the domain is finite `(N, 3)` positions inside `[0, box_size)` and strictly increasing `r_edges` ending at or below `box_size / 2`, and a violation raises `ValueError`. Snapshot figures receive the output's redshift in `metadata["redshift"]`. `mimic-plot` loads the figure registry named by the run file's model. The `sham` registry has no evolution figures, so the plain plotting command skips that stage for SHAM runs.

**Scatter figures** (`ax.scatter` + a `dilute` cap): compute every plotted axis (x and any y series) for the full resolution-filtered candidate set first, then call `select_scatter_sample(x, y_or_y_list, x_min, x_max, y_min, y_max, dilute)` to restrict to the display box *before* random-sampling down to `dilute`. Diluting first can spend nearly the whole sampling budget on points that fall outside a display window narrower than the candidate population, leaving the plot almost empty even with plenty of in-range data — see `specific_sfr.py`. Pass a list of y-arrays (not a single array) when several series share one x axis and one box (e.g. `mass_reservoir_scatter.py`'s stellar/cold/hot/ejected/ICS mass against halo mass) — a point is kept if x is in range and at least one series is.

## 5. Skip diagnostics

Two distinct skip paths (both summarized at the end of a run; per-plot reasons only with `--verbose`):

1. **Missing-property skip** (pre-call): a figure whose `PLOT_REQUIREMENTS` fields are absent from the data is skipped with a printed field list and the hint to enable physics modules. Expected for physics-free/halos-only runs.
2. **Validation skip** (in-call): the figure returned `(None, reason)` — e.g. "No data found after filtering", "All values in 'X' are <= 0". Expected when a run is tiny or a field is legitimately all-zero.

A third failure mode: an exception inside a figure is reported on stderr as `Error generating <name>: ...` (also with `--quiet`), the other figures are still drawn, the summary's `Failed plots` line names it and the exit status is 1. A binary partition that is empty, cut short or unreadable is not a skip: the run stops with exit status 1. And one trap: stale `__pycache__/*.pyc` under `figures/` can shadow reality after a figure is removed — clean pycache when the registry and disk disagree.

## 6. Adding a figure

1. Create `models/<model>/plots/figures/<new_plot>.py` with the correct signature and the validation-first pattern; use `get_profile_axes` for limits; return `(path, skip_msg)`.
2. Register in `figures/__init__.py`: `from . import <new_plot>`; append to `SNAPSHOT_PLOTS` or `EVOLUTION_PLOTS`; add `PLOT_REQUIREMENTS["<new_plot>"]`; add `PLOT_FUNCS["<new_plot>"] = <new_plot>.plot`.
3. Add the name to the model's profile lists (`plots/profiles/default.yaml` and any simulation-specific profile) — registry membership alone doesn't run it.
4. Test: `python plot/mimic-plot/mimic-plot.py --param-file=<run.yaml> --plots=<new_plot> --verbose`, then the plot suite (section 7). Model plots belong in the model package — never in `plot/mimic-plot/`.

## 7. Plot tests

`plot/mimic-plot/tests/test_plotting.sh` (needs venv + real run output; uses the Makefile defaults via `scripts/lib/defaults.sh`; `$PARAM_FILE` overridable) runs five CLI cases and eleven Python test programs; CI runs every `plot/mimic-plot/tests/test_*.py` but not the CLI cases, which need run output. Its `PARAM_FILE` must support the figures requested by those cases, including `hmf_evolution`. Each program is runnable directly with `python3 plot/mimic-plot/tests/test_<name>.py`; the `sham` target helper tests are in `test_figure_helpers.py`.

A model package's figures have their own tests under `models/<model>/plots/tests/` (`sage16`, `sage16rate`, `sage26` and `sage26rate` ship them), registered in the scientific tier through `models/<model>/modules/_tests/module_info.yaml` and needing no Mimic run: they bind the package's figure registry and a synthetic catalogue to the model-neutral harness in `tests/framework/plot_checks.py` and `plot_derivations.py`. The two rate packages, which extend their parents' figures, test only that the registry is the parent's, that they declare every field the figures name as an output property, and the modules they keep. Every registered figure must render, and its `PLOT_REQUIREMENTS` entry must name every field it reads unconditionally, so a new figure fails there until its entry is complete. A figure whose plotted quantity is derived (a normalisation, a selection, a unit conversion) gets a derivation row in `<model>_plot_derivations.py`: a hand-built catalogue and the points the figure must plot from it.

## 8. Programmatic analysis (outside the plot engine)

For ad-hoc analysis, reuse the engine's readers rather than hand-rolling: `plot/mimic-plot/output_schema.py` (`load_schema`, `dtype_from_schema(binary=True)`, `units_from_schema`, `descriptions_from_schema`, `mass_to_msun`) for binary; `plot/mimic-plot/hdf5_reader.py` or plain h5py for HDF5; the auto-generated `example_Mvir_Len_plot.py` in every output directory as a dependency-light starting point. Reading recipes: `mimic-run-and-operate`; measurement/validation helpers: `mimic-diagnostics-and-tooling`.

## Provenance and maintenance

Verified against the live repo 2026-07-04; registry counts and the clustering helper re-verified 2026-10-04; the registry counts, `sage26`'s included, re-verified 2026-11-08; the `SageNativeWidthError` handling checked against `mimic-plot.py` 2026-12-10. Re-verify drift-prone specifics:

```bash
grep -n '"--' plot/mimic-plot/mimic-plot.py | head -20                    # CLI flags
# repeat for sage26, hod, sham, halos-only; cat models/*/plots/figures.yaml for the packages that extend one
grep -n "SNAPSHOT_PLOTS\s*=\|EVOLUTION_PLOTS\s*=" models/sage16/plots/figures/__init__.py
grep -n "^def periodic_pair_counts\|^def correlation_function" plot/mimic-plot/output_utils.py
sed -n '/^def configure_plot_profile/,/^def read_mimic_yaml/p' plot/mimic-plot/mimic-plot.py  # profile stack order
# axis keys (xmin/xmax/ymin/ymax)
sed -n '308,341p' plot/mimic-plot/output_utils.py
# every hit should be under spatial_distribution
grep -rn "xlim:\|ylim:" models/*/plots/profiles/*.yaml simulations/*/plot_profile.yaml | head -5
ls plot/mimic-plot/tests/
```

The registry export names and figure contract are engine architecture (drift only with `mimic-plot.py`); the profile-stack order and the axis-key convention should be re-checked if `plot/mimic-plot/output_utils.py` or the shipped profiles change — the `xlim`/`ylim` grep above should only ever match `spatial_distribution` entries; a match against any other plot key means a new profile copied the wrong convention.
