---
name: mimic-run-and-operate
description: Running Mimic and interpreting what it produces. Load when a task involves executing ./mimic with a run YAML, choosing or editing a run file (modules/phases/parameters/output sections), disabling a physics module, running an empty pipeline or halos-only, verbosity and progress output (-v/-d/-q), the --skip or --compress flags, MPI runs (mpirun), chunked output (target_file_size_mb, forests_per_file), reading binary or HDF5 galaxy output (h5py, output_schema.json), the metadata/ reproducibility record, output file naming, snapshot selection (snapshot_list, a_list), or invoking mimic-plot on a finished run.
---

# Mimic Run and Operate

How to run the compiled `mimic` executable, control what it does with a run YAML, and read the artifacts it leaves behind. All paths are relative to the repo root.

## When to use / when NOT to use

Use this skill for: launching runs, editing run files, disabling modules, verbosity/progress, `--skip`/`--compress`, MPI execution, output file layout, reading binary/HDF5 outputs, the `metadata/` record, and the plotting quickstart.

Do NOT use it for:

- Environment setup, prerequisites, venv, make flags and library detection — see the `mimic-build-and-env` skill.
- The full catalog of every run-YAML key, CLI flag, and Make variable with defaults — see the `mimic-config-and-flags` skill.
- Plotting internals (registry, profiles, figure contract, skip diagnostics) — see the `mimic-plots-and-analysis` skill.
- A run that fails, crashes, or rejects its config — see the `mimic-debugging-playbook` skill.
- Adding simulations, readers, or understanding tree formats — see the `mimic-simulations-and-readers` skill.
- Claiming scientific results from a run's output — see the `mimic-scientific-method` skill (numbers before claims).
- Running a model over many parameter values with the bench, or fitting it to observations — see the `mimic-calibration` skill (the bench runs, verifies and stores them).

## First actions

1. Confirm what the executable was built for: `./mimic --build-info` prints the compiled model and simulation (with the version, git commit and build date) as one line of JSON, and exits without reading a run file. (`make info` reports Make's current selectors, which may differ from what an older executable was built with.) The binary embeds one pair; the run file must name the same pair.
2. Read the run file you are about to use, start to finish. It is short. Check `model.name`, `simulation.name`, `output.output_directory`, and the `modules:` section.
3. Confirm input data exists: `ls simulations/<sim>/snapshots/` (a gitignored symlink/directory — see the `mimic-build-and-env` skill if missing).
4. Run, capture output, check the exit code explicitly (commands below). Exit code 0 or it failed — never judge success from log text alone.

## Command anatomy and the golden rule

```bash
./mimic [-h|--help] [--build-info] [-v|--verbose] [-d|--debug] [-q|--quiet] [--skip] [--compress] <run.yaml>
```

**Golden rule:** the executable is compiled for exactly one MODEL/SIMULATION pair (chosen at `make` time; defaults sage16 + mini-millennium). The run file declares `model.name` and `simulation.name`; if either does not match what the binary was compiled for, startup rejects the run before any processing with `Run file selects model.name='X' but this executable was built with MODEL=Y` (and the analogous message for SIMULATION; `src/core/read_parameter_file.c`). There is no runtime model switching — rebuild with the other pair instead.

Canonical build → run → check sequences (each uses one consistent selector pair):

```bash
# Default pair: sage16 physics on mini-millennium
make
./mimic models/sage16/input/sage16_mini-millennium.yaml; echo "rc=$?"

# SHAM stellar mass matching on the horizontal fixture
make MODEL=sham SIMULATION=micro-uchuu-ascii-horizontal
./mimic models/sham/input/sham_micro-uchuu-ascii-horizontal.yaml; echo "rc=$?"

# SHAM on the real 100 Mpc/h micro-Uchuu box (needs simulations/micro-uchuu-horizontal/snapshots):
# one output epoch (snapshot 49), HDF5 under output/sham-micro-uchuu-horizontal/
make MODEL=sham SIMULATION=micro-uchuu-horizontal
./mimic models/sham/input/sham_micro-uchuu-horizontal.yaml; echo "rc=$?"

# HOD (creates satellite records; horizontal fixture with the audit, then the vertical run file)
make MODEL=hod SIMULATION=micro-uchuu-ascii-horizontal
./mimic models/hod/input/hod_micro-uchuu-ascii-horizontal.yaml; echo "rc=$?"
make MODEL=hod SIMULATION=mini-millennium         # vertical driver, no post_snapshot, no audit
./mimic models/hod/input/hod_mini-millennium.yaml; echo "rc=$?"

# HOD on the real micro-Uchuu box (eight output snapshots, HDF5 under output/hod-micro-uchuu-horizontal/)
make MODEL=hod SIMULATION=micro-uchuu-horizontal
./mimic models/hod/input/hod_micro-uchuu-horizontal.yaml; echo "rc=$?"

# Halos-only: empty model package, halo tracking with no galaxy physics
make MODEL=halos-only SIMULATION=mini-millennium
./mimic models/halos-only/input/halos-only_mini-millennium.yaml; echo "rc=$?"
```

`sham` matching runs and `hod` runs configured with a `post_snapshot` callback (the horizontal run files; the vertical `hod_mini-millennium.yaml` has none, so it writes no audit) are self-auditing: at INFO each output snapshot logs `HOD audit z=<z> hosts=<n> n_gal expected=<x> realised=<y> f_sat expected=<a> realised=<b>` or, for each matched quantity, a `SHAM floor` line and `SHAM audit quantity=<q> snapshot=<n> z=<z> candidates=<n> resolved=<n> assigned=<n> unresolved=<n> beyond=<n> ...` (`--verbose` adds the per-bin HOD lines), and a creating run's startup log carries the `Created-record identity space (...)` verdict. The flags distinguish sample members from other surviving rows (`sham` seeds every resolved subhalo and retires orphans; `hod` retains its Type 0 and Type 1 scaffold rows and creates sample satellites separately), so select the sample with `HODGhost == 0` or `ShamGhost == 0` (matched black holes: `BlackHoleMassStatus == 1`) before analysing (the plots do). Plot the one-epoch SHAM run with the plain `mimic-plot` command; the evolution stage is skipped for packages with no evolution figures (see `mimic-plots-and-analysis`).

## Run-file walkthrough (sage16 on mini-millennium)

`models/sage16/input/sage16_mini-millennium.yaml` is the reference run file. Section roles:

| Section | Role |
|---|---|
| `model.name: sage16` | Must match the compiled MODEL (golden rule above) |
| `simulation.name: mini-millennium` | Must match the compiled SIMULATION; pulls defaults from `simulations/mini-millennium/simulation_info.yaml` (run-file keys override them) |
| `output.output_filename: model` | Base name `<base>` for all output files |
| `output.output_directory: output/sage16-mini-millennium` | Where everything lands (see "Output location" below) |
| `output.output_format: hdf5` | `binary` or `hdf5` (`hdf5` needs an HDF5-enabled build, the default) |
| `output.snapshot_list: [63, 37, ...]` | Which snapshots to write; empty/omitted = all (see "Snapshot selection") |
| `SubSteps: 10` | Integration substeps per snapshot interval (timestep detail: `mimic-config-and-flags`) |
| `modules.pre_timestep:` | Modules run once per snapshot before substepping (sage16: reionization, infall budget, disk radius, merger clock) |
| `modules.phases:` | Ordered user-named substep phases; phase names execute in YAML order, once per substep. Within a discrete phase, dispatch is grouped by processing mode: full-halo modules first, immediate event consumers, then by-galaxy modules; see the `mimic-modules` ordering law. At most one phase may be the rate phase, whose entries are all `process_rates`: its substep pass integrates every module's declared transfers as one system, with no module order (among shipped run files only those of `sage16rate` and `sage26rate` configure one, `flows`; `models/sage16rate/ADAPTING.md` is the example). sage16 has `galaxy_physics` then `satellite_mergers` (merger resolution emitting the `merger` event, consumed by `sage_quasar_mode` and `sage_starburst_feedback` in per-event mode) |
| `modules.post_timestep:` | Modules run once per snapshot after substepping (empty for sage16) |
| `modules.rate_integration:` | Optional settings of the rate phase (`scheme`, the two tolerances, the two budgets, `check_purity`); refused without a rate phase; keys in the `mimic-config-and-flags` reference. A failed rate segment ends the run and writes `<output_directory>/rate_failure_task<N>.txt` (not removed by a later successful run; contents and triage: `docs/USER-GUIDE.md`, Troubleshooting) |
| `modules.post_snapshot:` | Optional, horizontal runs only: `process_snapshot` modules run once per snapshot, before it is inherited from or written, each call on its own task's rows (with more than one task the module must declare `snapshot_distribution: collective` and use the snapshot collectives for whole-population quantities); recorded in `RunProperties/EnabledModules` with phase `post_snapshot` (absent in sage16 run files) |
| `modules.parameters:` | Flat name→value map; the core supplies no module-parameter defaults, and a missing required parameter fails that module's `init()` (a module may declare optional parameters or mutually exclusive alternatives and check which ones its configuration needs) |

Unknown keys inside fixed-schema sections are rejected at startup (`model:`, `simulation:`, `input:`, `output:`, `plotting:`, and `modules:`). Top-level timestep keys (`SubSteps`, `TimestepScheme`, `MinDynamicSubsteps`, `MaxDynamicSubsteps`) are exact-spelling keys with no top-level whitelist, so a stray top-level key can be ignored; a key repeated in any mapping, the top level included, is refused at startup (naming the key, the mapping and the file). Use the `mimic-config-and-flags` skill when editing run-file structure.

### Empty pipeline and halos-only

Both routes below give the population of the shipped `halos-only` configuration only with the same input and the same `model.seed_all_subhalos` (`true` in the `sham` run files, default `false` in the `halos-only` ones). To run halo tracking with zero galaxy physics you have two routes:

1. In any run file, empty the pipeline:

```yaml
modules:
  phases: {}
  parameters: {}
```

2. Or build `MODEL=halos-only` and use its shipped run file — the halos-only package IS the empty pipeline as a maintained model package, which is the better choice for anything you will repeat or share.

### Disabling a module safely — transport coupling warning

Deleting one line from `modules.phases:` is only safe for a self-contained module. Many sage16 modules are **calculate/apply pairs** coupled by transport properties (accumulator fields carried between modules within a substep; see the `mimic-properties` skill). Removing one half leaves the other half consuming zeros or accumulating values nobody applies. Verified coupled pairs in the shipped sage16 pipeline:

- `sage_calculate_cooling_budget` → `sage_apply_cooling` (with `sage_radio_mode_heating` adjusting the budget in between)
- `sage_calculate_supernova_feedback` → `sage_apply_star_formation_supernova` (which also consumes `sage_calculate_star_formation`'s output)
- `sage_apply_star_formation_supernova` produces `NewStellarMass`, consumed by `sage_apply_metal_enrichment`

Rule: to disable a physics process, remove the whole coupled chain, and check each module's `module_info.yaml` `dependencies:` block first. Some modules also enforce ordering at init and will FATAL if their partner is missing or misordered — that failure is your friend; do not work around it. Missing required parameters of enabled modules fail during module `init()`; an entry in `modules.parameters:` that no configured module reads is refused at startup, so disabling a module also means removing the keys only it read (`scripts/lint_parameter_usage.py` is a different check: it compares C parameter loads against `module_info.yaml`).

The core carries orphans forward until a module retires them: a galaxy inherited from a halo that is not its descendant's main progenitor becomes `Type` 2 (a branch without a descendant simply ends), and only a module removes an orphan, by setting `Type` 3. A SAGE pipeline without the merger-resolution module (`sage_resolve_mergers_and_disruption`, `sage26_resolve_mergers_and_disruption`) and without the `process_per_event` entries that consume its events therefore keeps its orphans, so such a run writes many more galaxies and any count or all-galaxy statistic includes them. Nothing warns of it. Other packages can have their own retirement rules.

## Horizontal runs

`input.processing_order: horizontal` selects the second live driver, `run_horizontal_driver()` (`src/core/horizontal_driver.c`), reached through the same `./mimic <run.yaml>` invocation as any other run. `micro-uchuu-ascii-horizontal` is the shipped example package, with its own run files:

```bash
make MODEL=halos-only SIMULATION=micro-uchuu-ascii-horizontal
./mimic models/halos-only/input/halos-only_micro-uchuu-ascii-horizontal.yaml; echo "rc=$?"
```

Two restrictions are enforced at config time, before any snapshot file is opened (`validate_and_postprocess()`, `src/core/read_parameter_file.c`); a third applies to multi-rank and chunked (`forest_chunks` above 1) runs once the dataset has been opened; and a fourth, `modules.post_snapshot` with `forest_chunks` above 1, is also rejected at config time (see the `forest_chunks` bullet below):

- **HDF5-only** — `output.output_format: binary` is rejected ("horizontal runs are HDF5-only").
- **No `--skip`** — resume is not supported for horizontal runs in this phase; the flag is rejected rather than silently ignored.
- **Multi-rank and chunked runs need a forest-blocked version 3 dataset** — `NTask > 1` or `forest_chunks > 1` (on any rank count) is accepted at configuration; the driver then refuses, at startup after `open_run`, a dataset whose `ForestIndex` falls along any slab (for example a Consistent-Trees ASCII dataset converted before the forest-rank identity convention; every route is forest-blocked by construction now), with a message saying to run it with one rank and `forest_chunks: 1`.
- **`input.forest_chunks: G` bounds memory when a horizontal run does not fit.** Each rank sweeps its forests in `G` chunks, holding only the chunk's rows of the retained generations; output is unchanged at every `G`. It is refused at startup for non-forest-blocked input (as multi-rank is) and rejected at configuration with a `post_snapshot` phase (snapshot modules need `forest_chunks: 1`). Choose `G` from the `--verbose` sizing lines and confirm with peak RSS (on macOS under `MallocLargeCache=0`, or the allocator's cache of freed buffers inflates it several-fold); a forest is never split, so the largest forest's share of the widest slab is a floor no `G` passes. Measured values and the full procedure: the user guide's "Retained generations and memory".

The driver calls the reader's `open_run` before processing anything, so the dataset's open-time checks (structure, headers, a_list and physical agreement, identity bounds and, for version 3, `/schema` against the package) run up front and it aborts on any violation it detects; link ranges and target snapshots are checked as each slab loads, and chain topology, `SourceHaloID` order and `Len ≥ 0` are producer obligations it does not re-check. It then sweeps snapshots in increasing time order holding a pool of retained snapshot generations: each generation (raw slab, processed state, galaxies) stays live until the latest snapshot any of its halos names as a descendant has been processed. Adjacent input (version 3 with `links_adjacent = 1`) never holds more than two; gapped version 3 input can hold more, up to its longest descendant span plus one (mini-Millennium at most three, because its longest descendant span is 2). The run memory profile's `R` lines report the peak generations and bytes, and the optional `input.retention_memory_ceiling_mb` refuses a generation before allocation (see the `mimic-config-and-flags` skill). Output differences from a vertical run, all deliberate: no `Ntrees` attribute and no `TreeHalosPerSnap` dataset on any `Snap%03d/Galaxies` group (omitted entirely, not zero or empty); `TotHalosPerSnap` is `int64` rather than `int` (the same widened type a vertical run's output now also carries); a horizontal run writes one HDF5 partition file per requested output snapshot (named by that snapshot's number) plus the master, with per-partition cleanup — a finalised partition file survives a later failure (at `forest_chunks: 1` closing is finalising; under chunking a partition is removed on failure until its last chunk finalises it, see the user guide's failure window); `RunProperties/Version/hdf5_format_version` reads `1.2`. Full driver mechanics (the retention pool and its horizons, per-generation galaxy pools, the parity checklist, the output-partition seam): `docs/DEVELOPER-GUIDE.md` → "The Horizontal Driver".

**The cross-format identity gate** is how the horizontal driver is validated against the vertical driver end to end: same `UniqueGalaxyID` set per output snapshot, per-ID bitwise-identical fields, no tolerance. It is a **manual, dataset-present operation** — `make MODEL=halos-only SIMULATION=micro-uchuu-ascii-horizontal tests-scientific` on a machine holding both the `micro-uchuu-ascii` and `micro-uchuu-ascii-horizontal` datasets — not part of the default-pair suite, CI, or any automated tier; it fails loudly rather than skipping when a dataset is absent. See `docs/DEVELOPER-GUIDE.md` → "The cross-format identity gate" and the `mimic-validation-and-qa` skill.

**Version 3 packages.** `mini-millennium-horizontal`, `micro-uchuu-ascii-horizontal`, `shin-uchuu-ascii-horizontal`, `micro-uchuu-horizontal`, `micro-uchuu-hdf5-horizontal`, `millennium-horizontal` and `mini-uchuu-horizontal` read horizontal-HDF5 version 3 and run like any horizontal package (`make MODEL=halos-only SIMULATION=<package>`, then `./mimic models/halos-only/input/halos-only_<package>.yaml`; a `sage16` run file ships for every version 3 package, but only mini-Millennium, micro-Uchuu `consistent_trees_ascii` and Shin-Uchuu are validated under `sage16`, Shin-Uchuu on evidence of a different kind: its dataset is the cut one). Each needs its `snapshots/` link pointed at a dataset you convert with `convert/mimic-convert/convert_trees.py` (the package README has the command; the converter refuses a source carrying the flyby-demotion signature, see the `mimic-simulations-and-readers` skill; Shin-Uchuu's production dataset is the cut one, made as its README records, and `convert_trees.py ingest --cut-table` is the route from the repository, with the evidence limit stated there). `convert/mimic-convert/rewrite_trees.py` offers `cut`, which cuts a horizontal dataset slab by slab, and a self-testing `noop`, and reads no ASCII; `convert/mimic-convert/forest_census.py` is the census that measures a dataset's forests and builds the cut table that the rewriter applies. Only the gated routes are supported (the table under `convert/mimic-convert/HORIZONTAL-HDF5-FORMAT.md#v3-runtime-support` is the authority: seven routes, `halos-only` on every route (Shin-Uchuu's only on its subset gate), and `sage16` on mini-Millennium, micro-Uchuu `consistent_trees_ascii` and Shin-Uchuu only); each package's own gate is `make MODEL=halos-only SIMULATION=<package> tests-scientific`, manual and dataset-present (Shin-Uchuu's subset gate is kept, with `shin-uchuu-ascii`, on the `shin-uchuu/ascii-validation` branch, so on `main` its evidence is recorded only; Shin-Uchuu's gate on `main` is the reverse-direction one, run with `SIMULATION=shin-uchuu`, which skips while `MIMIC_SHIN_UCHUU_CUT_SUBSET_LHALO` or `MIMIC_SHIN_UCHUU_CUT_SUBSET_DATASET` is unset). **Full Uchuu is not claimed** (chunking exists, but it is storage-bound). Memory follows the widest snapshots and the longest gaps, not total halos: the whole-simulation `halos-only` parity-gate runs held at most 33.5 GB (Millennium, gapped) and 47.1 GB (mini-Uchuu) in the retention pool.

## What a run produces

Everything goes into `output.output_directory`. Both formats ALWAYS get a `metadata/` directory.

**HDF5 format** (`output_format: hdf5`):

- Per-file outputs `<base>_NNN.hdf5` (`%03d` numbering), one per output partition. **Vertical:** numbered by input chunk/file number (e.g. `model_000.hdf5`); each holds `Snap<NNN>/Galaxies` (structured galaxy dataset) and `Snap<NNN>/TreeHalosPerSnap` for every requested output snapshot. **Horizontal:** numbered by the snapshot number it holds (e.g. `model_049.hdf5`, one file per requested output snapshot); each holds exactly one `Snap<NNN>/Galaxies` group — its own — with no `Ntrees` attribute and no `TreeHalosPerSnap` dataset, ever.
- A master file `<base>.hdf5` containing external links to the per-file outputs plus its own `RunProperties`. Open the master for whole-run access; keep it in the same directory as the per-file outputs or the links break.
- `RunProperties/` (in the master AND every per-file output, `src/io/output/metadata_hdf5.c`): `Version` group (git branch/commit, build date), `EnabledModules`, `EventContracts`, `Parameters` (compound datasets — omitted when empty, e.g. an empty pipeline writes no `EnabledModules`), `Redshifts`, and per-file `FieldMetadata` (compound dataset of field_name/units/description rows). The master file's `RunProperties` group also carries the run's settings as attributes, the substep rule among them (`SubSteps`, `TimestepScheme`, `MinDynamicSubsteps`, `MaxDynamicSubsteps`). **This is the reproducibility record**: months later, the HDF5 file alone recovers exactly which pipeline (modules, order, event wiring) and which parameter values produced it, without the original YAML.
- Rate phase records, written only when the run file configures a rate phase (a phase under `modules.phases` whose modules all run `process_rates`; `modules.rate_integration` holds its settings; no `hdf5_format_version` change): `RunProperties/RateTransfers` in the master AND every per-file output, one row per configured transfer in global transfer order (`module`, `transfer`, `from`, `to`, `from_record`, `to_record`, `kind`, `master`); `RunProperties/RateIntegration` in the master only, with attributes `scheme`, `relative_tolerance`, `absolute_tolerance`, `max_steps_per_segment`, `max_rejections_per_step`, `check_purity`, `method` and the step statistics as datasets (`StepTotals`, `StepMaxima`, `KMaxHistogram`, `AcceptedStepsHistogram`, `DeclaredDiscreteChanges`), merged over MPI tasks by integer sum and maximum so they are identical for any task count. Each histogram sums to `StepTotals.segments`. Every rate-phase run also logs one `Rate integration:` summary line at the end — the only record a binary-output run keeps. Field meanings: the user guide's "Reading HDF5 Output".

**Binary format** (`output_format: binary`):

- One file per output snapshot per chunk: `<base>_z<z.zzz>_<n>` (e.g. `model_z0.000_0` — redshift to 3 decimals, then chunk number; `src/io/output/util.c`).

**Both formats** also get `example_Mvir_Len_plot.py` auto-written into the output directory (`src/io/output/python_example.c`, called unconditionally from `main.c`) — a runnable, self-contained first-look script.

**metadata/ (both formats)** — verified layout in `tests/data/output/baseline/{binary,hdf5}/metadata/`:

- `output_schema.json` — the binary record layout and field units for THIS run
- a copy of the run YAML, the simulation config, the `a_list`, and `version_info.json` (git version of the code that ran)

**Rule: binary outputs travel WITH their `metadata/` directory.** An old run is read with its OWN `output_schema.json`, never with the current checkout's generated schema — property layouts change between versions, and the run-local schema is the only authoritative description of those bytes.

## Reading outputs

### HDF5 with h5py (venv has h5py)

```python
import h5py

with h5py.File("output/sage16-mini-millennium/model_000.hdf5", "r") as f:
    gals = f["Snap063/Galaxies"]              # structured dataset, one row per galaxy
    mvir = gals["Mvir"][:]
    meta = f["RunProperties/FieldMetadata"][:]  # compound rows: field_name, units, description
    units = {r["field_name"].decode(): r["units"].decode() for r in meta}
```

Structure verified against `tests/data/output/baseline/hdf5/model_000.hdf5`. For quick structure checks use `h5ls -r <file>`; deeper inspection recipes live in the `mimic-diagnostics-and-tooling` skill.

### Binary with the run-local schema

Binary file layout: `int32 ntrees`, `int32 ngalaxies`, `int32[ntrees]` galaxies-per-tree, then `ngalaxies` fixed-size records as described by `output_schema.json`. Use the reader shipped in `plot/mimic-plot/output_schema.py` (functions verified: `load_schema(output_path)`, `dtype_from_schema(schema, *, binary=True)`, `units_from_schema(schema)`, `mass_to_msun(values, unit_label, hubble_h)`):

```python
import sys
import numpy as np

sys.path.insert(0, "plot/mimic-plot")
from output_schema import load_schema, dtype_from_schema, units_from_schema

path = "output/sage16-mini-millennium/model_z0.000_0"
schema = load_schema(path)          # finds <dir>/metadata/output_schema.json automatically
dtype = dtype_from_schema(schema)   # binary=True: offsets + padded record size
units = units_from_schema(schema)   # {field_name: unit_label}

with open(path, "rb") as fh:
    ntrees = np.fromfile(fh, np.int32, 1)[0]
    ngals = np.fromfile(fh, np.int32, 1)[0]
    per_tree = np.fromfile(fh, np.int32, ntrees)
    galaxies = np.fromfile(fh, dtype, ngals)

print(ngals, galaxies["Mvir"][:5], units["Mvir"])
```

## Verbosity, progress, and capture

| Flag | Effect |
|---|---|
| (none) | INFO and above; interactive terminals get an in-place progress bar |
| `-v` / `--verbose` | Adds VERBOSE_LOG lines and context (timestamp, file:line) |
| `-d` / `--debug` | Everything, including rate-limited DEBUG_LOG output |
| `-q` / `--quiet` | Warnings and errors only; progress output suppressed |

Progress behavior: on a TTY the progress bar redraws in place; when stdout is redirected to a file, progress falls back to discrete lines at 5% boundaries so logs stay readable; `--quiet` suppresses progress entirely. Canonical capture (archive/ is a gitignored machine-local dir — `mkdir` it if absent):

```bash
mkdir -p archive/run-logs
./mimic models/sage16/input/sage16_mini-millennium.yaml \
    > archive/run-logs/run.log 2>&1; rc=$?
tail -n 30 archive/run-logs/run.log; echo "rc=$rc"
```

Exit code 0 or it failed — treat any non-zero code as a real failure regardless of log text.

## --skip and --compress

- `--skip`: before processing each partition (input file/chunk), Mimic checks whether ALL of its output files already exist. All present → the partition is skipped (resume/restart support). **Some but not all present → FATAL**: a partial chunk means an interrupted write, and Mimic refuses to guess. Remove the partial files or rerun the whole partition without `--skip`; the refusal itself deletes nothing. The vertical driver also keeps an in-flight marker, `<OutputDir>/<base>_<NNN>.inflight`, from just before it claims a partition's files until they are closed, so a kill or an `MPI_Abort` leaves the marker behind; `--skip` redoes any marked partition whatever its files hold, which is what makes resume safe after an aborted multi-rank run.
- `--compress`: HDF5 only — enables gzip compression on galaxy datasets (off by default). This is byte-level compression: values are bit-identical on read, only file size changes. Silently irrelevant for binary output. There is no YAML key for compression; the CLI flag is the only switch.

## MPI runs

```bash
make USE-MPI=yes          # requires mpicc; note USE-MPI=no still ENABLES it — omit to disable
mpirun -np 4 ./mimic models/sage16/input/sage16_mini-millennium.yaml
```

- Parallelism is over input partitions (tree files for L-Halo formats, enumerated chunks for consistent-trees): ranks divide the partition list; there is no intra-tree parallelism.
- **L-Halo binary guidance:** choose a rank count that divides the tree-file count (mini-millennium ships 8 files: 1, 2, 4, or 8 ranks) so no rank idles.
- **Consistent-trees:** chunk identities are independent of the rank count (NTask), so output chunk numbering — and `--skip` resume — is stable if you rerun with a different `-np`.
- Multi-rank logging: every rank logs, each line prefixed `task <n>:`; there are no per-rank log fallback files. Run metadata is written once, by rank 0, and a fatal error on any rank ends the whole job (`MPI_Abort`). After an aborted multi-rank vertical run, `--skip` redoes the partitions the abort left marked in flight, so no manual cleanup is needed; a horizontal run has no `--skip`, so delete its in-progress partitions before rerunning.
- **Horizontal runs distribute by forest, not by file.** Launch from the repository root (`mpirun --oversubscribe` on a machine with fewer cores than ranks). Under `NTask > 1` each rank writes `<base>_<snap:03d>_task<task:03d>.hdf5` per requested snapshot (an empty partition when it holds no galaxies there) and rank 0 writes the master with `Snap<snap>/File<snap>_task<task>` links; at `-np 1` the names are the serial ones. Rank 0 logs the partition at INFO. `retention_memory_ceiling_mb` is per rank (per chunk, with `forest_chunks`), and chunks compose with ranks (each rank sweeps its own forests in `G` chunks, one at a time). With `NTask > 1`, every `post_snapshot` module must declare `snapshot_distribution: collective` (the `sham` matching modules and `hod_populate` do); a `serial_only` module requires one task. To prove a change, compare a serial and an MPI output with `scripts/compare_cross_format_identity.py --compare-created`, or run `make tests-distributed`.

## Chunked output

Two run-YAML knobs under `output:` control how many output files a run produces (details and defaults in the `mimic-config-and-flags` skill):

- `target_file_size_mb`: size-based chunking — Mimic groups forests into chunks aiming at this output size.
- `forests_per_file`: fixed count per output file. Setting it > 0 overrides size-based chunking.
- **Consistent-trees ASCII requires `forests_per_file > 0`** — the ASCII reader cannot cost forests ahead of time, so size-based chunking is unavailable there.
- Resume semantics: chunk boundaries are deterministic for a given config, so `--skip` after an interruption re-derives the same chunk list and skips completed chunks; changing chunking knobs between runs changes the chunk list, making old outputs unmatchable — start a fresh output directory instead.

## Plotting quickstart

```bash
source mimic_venv/bin/activate
python plot/mimic-plot/mimic-plot.py --param-file=models/sage16/input/sage16_mini-millennium.yaml
```

- Figures land under `<output_dir>/plots/`.
- The plot registry is model-local (`models/<model>/plots/figures/`), so the MODEL your build/run used must match the run file you pass — same golden rule as running.
- Fastest first look at a binary run: `python output/<run>/example_Mvir_Len_plot.py` (auto-generated, self-contained).
- Everything deeper (flags, profiles, skip diagnostics, adding figures): the `mimic-plots-and-analysis` skill.

## Output location

- `output.output_directory` may be any writable path. The repo's `output/` is a gitignored machine-local symlink on the maintainer's machine and may not exist on a fresh clone — Mimic creates output directories automatically, so a plain `output/` directory simply appears, or point the key anywhere else.
- Relative paths resolve from the directory you invoke `./mimic` from (the process CWD), not from the run file's location. Invoke from the repo root for the shipped run files to behave as written.

## Snapshot selection

- `output.snapshot_list: [63, 37, ...]` writes only those snapshots; empty list or omitted key = write all snapshots. It is not the scale-factor list (`input.snapshot_list_file`), and it does not change the width of a per-snapshot array property: every written galaxy carries all N elements, N being the entry count of the compiled simulation package's scale-factor list, and a run whose own `input.snapshot_list_file` has more entries is refused at start-up (`Snapshot list '<path>' has <n> entries, more than the <N> elements ...`).
- Snapshot indices are defined by the simulation's `a_list` file (`simulations/<sim>/<sim>.a_list`): one scale factor per line, earliest → latest; line N (0-based) is snapshot N. The last line is normally a=1.0, i.e. z=0 — so for mini-millennium's 64 snapshots, snapshot 63 is z=0.
- Mimic processes the full tree whatever `output.snapshot_list` selects. Modules can use that selection too: `sham` accumulates histories at every snapshot and matches only at output snapshots, and `hod` draws its occupation only at output snapshots.

## Provenance and maintenance

Facts verified against the repo on 2026-07-04; the horizontal run mechanics added 2026-08-12 once `run_horizontal_driver()` landed; the repeated-key refusal, the `RunProperties` attributes and the snapshot-list distinction added 2026-12-10 and checked against the code then. Re-verify before trusting anything volatile:

- Horizontal config-time rejections: `grep -n "horizontal runs are HDF5-only\|resume is not supported for horizontal" src/core/read_parameter_file.c`; the multi-rank refusals are in `src/core/horizontal_driver.c` (`grep -n "forest-blocked" src/core/horizontal_driver.c`)
- Snapshot output schema differences: `grep -n "horizontal_run\|Ntrees\|TotHalosPerSnap" src/io/output/hdf5.c | head`

- CLI flags and usage text: `grep -n "usage\|--skip\|--compress\|--quiet" src/core/main.c`
- Mismatch FATAL and unknown-key rejection: `grep -n "FATAL\|model.name\|Unknown" src/core/read_parameter_file.c | head`
- Shipped sage16 pipeline and coupled pairs: `cat models/sage16/input/sage16_mini-millennium.yaml`
- Output naming and metadata contents: `ls tests/data/output/baseline/binary tests/data/output/baseline/hdf5{,/metadata}`
- Binary header/record layout: `grep -n "ntrees\|fwrite" src/io/output/binary.c | head`
- Schema reader API: `grep -n "^def " plot/mimic-plot/output_schema.py`
- Skip/partial-chunk behavior: `grep -rn "skip" src/core/vertical_driver.c | head`
- Compression flag plumbing: `grep -rn "compress" src/core/main.c src/io/output/hdf5.c | head`
- Chunking knobs: `grep -n "forests_per_file\|target_file_size_mb" src/core/read_parameter_file.c`
- Progress fallback: `grep -rn "5\|isatty" src/util/progress*.c 2>/dev/null || grep -rln "progress" src/util/`
