# Mimic User Guide

**How to install Mimic, generate galaxy catalogues, configure the physics, and analyse the results.**

Mimic turns dark-matter halo merger trees into mock galaxy catalogues. You give it three things: a **simulation package** (the merger trees plus their cosmology and units), a **model package** (the galaxy physics, as runtime-configurable modules), and a **run file** (a YAML file pairing the two and setting parameters). It gives you back a catalogue of galaxies — masses, gas reservoirs, star formation rates, positions — at the redshifts you ask for, plus enough metadata to reproduce and interpret the run later.

This guide works through that journey using the current default configuration — the `sage16` model package run on the mini-Millennium simulation — purely as a worked example. Everything generalises: models and simulations are both interchangeable packages, and every pairing follows the same workflow, run-file structure, and output conventions. Wherever you see `sage16` or `mini-millennium` in a path below, substitute the packages you are actually using.

If you're still deciding whether Mimic fits your science, start with the [README](../README.md). If you want to modify or extend the code, see the [Developer Guide](DEVELOPER-GUIDE.md).

---

## Table of Contents

1. [Getting Set Up](#getting-set-up)
2. [Your First Galaxy Catalogue](#your-first-galaxy-catalogue)
3. [How Mimic Processes a Run](#how-mimic-processes-a-run)
4. [Configuring Your Runs](#configuring-your-runs)
5. [Choosing Model and Simulation Packages](#choosing-model-and-simulation-packages)
6. [Working With Your Catalogue](#working-with-your-catalogue)
7. [Plotting](#plotting)
8. [Calibrating a Model Against Observations](#calibrating-a-model-against-observations)
9. [Troubleshooting](#troubleshooting)
10. [Documentation Directory](#documentation-directory)
11. [Citations](#citations)

---

## Getting Set Up

### Prerequisites

Required:

- C compiler (`gcc` or `clang`)
- GNU Make
- Python 3.12, the one version Mimic is developed and tested on, named in `.python-version`, which CI and `scripts/first_run.sh` read. `first_run.sh` stops with install hints when `python3.12` is not on your `PATH` (for example `uv python install 3.12` or `brew install python@3.12`), and when an existing `mimic_venv` was built on another Python (move it to `archive/` and rerun); `MIMIC_ALLOW_UNTESTED_PYTHON=1` makes it use `python3` instead, with a warning.

Mimic is tested on macOS (arm64, Apple Clang), where the physics baselines are generated, and on Ubuntu 26.04 in CI (its `gcc`, HDF5 1.14 and Open MPI 5.0); no minimum compiler or library versions are claimed, and `make info` reports what a build detected.

Optional:

- HDF5 development libraries for HDF5 input/output (recommended; on macOS, `brew install hdf5`)
- MPI libraries for parallel processing across tree files
- `clang-format`, `black`, and `isort` if you plan to contribute code

### Quick Setup

```bash
git clone https://github.com/darrencroton/mimic.git
cd mimic
./scripts/first_run.sh
make
```

`first_run.sh` prepares the standard local environment: it creates required directories, downloads the mini-Millennium test data (~270 MB of merger trees), and creates the `mimic_venv/` Python virtual environment used by the plotting tools, installing the packages pinned in `requirements.txt` (it reinstalls them on every run, so a drifted environment is repaired).

### Build Options

```bash
make                                          # default: sage16 model + mini-Millennium simulation
make MODEL=sham SIMULATION=micro-uchuu-ascii-horizontal  # SHAM fixture build
make MODEL=hod SIMULATION=micro-uchuu-ascii-horizontal   # build the HOD model (creates satellite records)
make MODEL=halos-only SIMULATION=mini-millennium  # halo catalogue only, no galaxy physics
make -j$(nproc)                               # parallel build (on macOS use e.g. make -j8)
make USE-HDF5=no                              # build without HDF5 (binary output only)
make USE-MPI=yes                              # build with MPI support
make info                                     # show detected compiler, libraries, and selected packages
```

The default build compiles with `-g -O2` and the warning set `-Wall -Wextra -Wshadow -Wformat-security -Wundef`, with no link-time optimisation and no `-march` flag, so the executable runs on any CPU of its architecture; `make info` prints the exact compile and link flags. `EXTRA_CFLAGS` and `EXTRA_LDFLAGS` append compiler and linker flags for benchmarking, profiling and sanitizer builds. Candidate flag sets were measured on mini-Millennium and none beat `-O2` by a resolved margin on both drivers (see the [changelog](../CHANGELOG.md)), so none is in the default.

A Mimic executable is compiled against **one model package and one simulation package at a time**. `MODEL` selects which `models/<model>/` package contributes galaxy properties, physics modules, and plots; `SIMULATION` selects which `simulations/<simulation>/` package contributes catalogue halo properties. A model package can intentionally provide no galaxy physics: `halos-only` is the shipped package for dark-matter halo catalogue exploration. The defaults are `DEFAULT_MODEL` (`sage16`) and `DEFAULT_SIMULATION` (`mini-millennium`) near the top of the `Makefile`, so plain `make` builds the shipped full-physics example. Override them per invocation, or edit the defaults if you mainly work with a different pair. If a selected package does not exist, the build stops with an `Unknown MODEL` or `Unknown SIMULATION` error rather than silently mis-building.

This pairing is enforced at runtime too: a run file whose `model.name` or `simulation.name` does not match the executable fails at startup, so you can't accidentally analyse output produced by the wrong physics. Mimic derives package paths from those names: `models/<model>` and `simulations/<simulation>`. If you want to mix modules from different model families, create a new `models/<model>/` package and reconcile property names, parameters, units, dependencies, tests, and plots there — see the [Developer Guide](DEVELOPER-GUIDE.md#module-communication).

### Manual Setup

Use this only if `first_run.sh` fails or you are intentionally setting up pieces by hand:

```bash
mkdir -p simulations/mini-millennium/snapshots

cd simulations/mini-millennium/snapshots
wget "https://www.dropbox.com/s/l5ukpo7ar3rgxo4/mini-millennium-treefiles.tar?dl=0" \
     -O mini-millennium-treefiles.tar
tar -xf mini-millennium-treefiles.tar
rm mini-millennium-treefiles.tar
cd ../../..

python3.12 -m venv mimic_venv
source mimic_venv/bin/activate
pip install -r requirements.txt
deactivate

make
```

Relative paths in the run file are resolved from the directory where you run `./mimic`. If path confusion occurs, use absolute paths for `output.output_directory`, `input.simulation_dir`, and `input.snapshot_list_file`. Mimic creates the output directory automatically, but input data paths must already exist.

---

## Your First Galaxy Catalogue

With the build done, generate a catalogue:

```bash
./mimic models/sage16/input/sage16_mini-millennium.yaml
```

This reads the mini-Millennium merger trees, evolves galaxies through the default model's full physics pipeline — for `sage16`, that's reionization, gas infall, cooling, star formation, supernova and AGN feedback, and mergers — and writes a catalogue for eight snapshots between z ≈ 8 and z = 0. On a laptop it takes well under a minute. Mimic returns exit code 0 on success; treat any non-zero exit code as a failed run.

You now have, under `output/sage16-mini-millennium/`:

- `model_000.hdf5` … — per-tree-file galaxy catalogues
- `model.hdf5` — a master file linking them together, so you can analyse the run as one dataset
- `metadata/` — the run's output schema and provenance (`version_info.json` names the build's release version, commit and branch, the compiler that built it, and the run-time versions of libyaml, HDF5 and MPI)
- `example_Mvir_Len_plot.py` — a ready-to-run Python script, pre-configured for this run's format, filename, snapshots, and cosmology

The example script is the fastest way to take a first look:

```bash
source mimic_venv/bin/activate
python output/sage16-mini-millennium/example_Mvir_Len_plot.py
```

It prints the full list of output fields and produces a halo mass scatter plot — confirmation that the catalogue is real and readable. Then generate the standard diagnostic figures:

```bash
python plot/mimic-plot/mimic-plot.py --param-file=models/sage16/input/sage16_mini-millennium.yaml
deactivate
```

Look in `output/sage16-mini-millennium/plots/` for the stellar mass function, baryonic Tully-Fisher relation, gas fractions, star formation history, and more.

### Command-Line Options

```bash
./mimic <run_file.yaml>
```

| Flag | Output | Use case |
| --- | --- | --- |
| default | INFO, WARNING, ERROR | Normal interactive runs |
| `--verbose`, `-v` | Adds timestamp and file:line context | Detailed run logs |
| `--debug`, `-d` | Adds DEBUG messages | Troubleshooting module/configuration issues |
| `--quiet`, `-q` | WARNING and ERROR only, plus the run memory profile below | Batch or production runs |
| `--skip` | Skips existing output files | Resume interrupted runs |
| `--compress` | gzip-compresses HDF5 galaxy output (off by default) | Disk-constrained or archival runs |
| `--build-info` | Prints one JSON line naming the model and simulation the executable was built for, with its version, commit and build date, then exits; takes no run file and starts no MPI, so run it without a launcher (under `mpirun` each process prints its own line) | Checking which build you have, or asking it from a script |

`./mimic --build-info` prints, for example, `{"model": "sage16", "simulation": "mini-millennium", "version": "v1.2", "git_commit": "<40-character hash>", "build_date": "2026-12-25"}`; `version`, `git_commit` and `build_date` are the values the HDF5 `RunProperties/Version` group records for a run of that build (`metadata/version_info.json` records the same version and commit) (`unknown` for a commit when the build was not made in a git checkout). A tool should read it rather than parse the message Mimic gives a run file that names another model or simulation.

`--compress` trades a little CPU for roughly half the HDF5 file size and changes only the on-disk byte layout, not the stored values. It has no effect on binary output. Leave it off unless disk space is a constraint.

During tree processing Mimic prints a banner line summarising the configured input file range, then shows a single unified live progress bar (percentage, item counts, elapsed time, and ETA) spanning all input files when standard output is an interactive terminal, marking completion with "✓" in place. The bar fits itself to the terminal width, dropping the counts, then the bar itself, on narrow terminals; log messages print above it; and the cursor stays visible, parked on the line below the bar, so interrupting a run never leaves the shell without a cursor. When output is redirected to a file or pipe, or when running under MPI with more than one rank, it falls back to bar-format log lines at every 5% boundary plus a "Completed input file" checkpoint per file instead of an in-place bar, keeping captured logs and multi-rank output clean. `--quiet` suppresses the progress display entirely.

**The run memory profile.** Every successful run ends with a short memory block — a run that aborts never reaches it — printed at every verbosity including `--quiet`, because these figures cannot be recovered afterwards without repeating the run:

```text
Run memory profile (GB = 1e9 B):
  Peak process RSS: 0.037 GB
  Output buffer capacity C: 15869 records at 184 B = 0.003 GB
  Output population P: 14648 records
  Galaxy pool high-water G: 15525 galaxies at 176 B = 0.003 GB
  Galaxy pool allocated: 24576 slots in 2 chunks = 0.004 GB (36.8% chunk slack)
  Retained generations R: unmeasured (no horizontal generation was retained)
```

| Line | Meaning |
| --- | --- |
| Peak process RSS | The largest resident memory the process reached, from the operating system. This is the number to plan a large run against — it includes everything, whereas the lines below cover only the two structures whose size cannot be derived from the input count |
| Output buffer capacity `C` | Records the output buffer was sized to hold. It is seeded at the input size plus 5% headroom (at least 1,000 records) and grows geometrically if the output outgrows that, so it is at least `P` and normally only modestly above it |
| Output population `P` | The largest population any one live buffer reached: galaxies emitted plus orphans carried forward. Scoped to whatever the driver keeps live — one snapshot for horizontal input, one tree for vertical — not a run-wide total |
| Galaxy pool high-water `G` | The most galaxies live at once. It can exceed `P`, because galaxies consumed by mergers are allocated but never written |
| Galaxy pool allocated | What the pool holds resident, and how much of that is unused slack in its last chunk |
| Retained generations `R` | Horizontal runs only: the most snapshot generations the driver held at once, followed by a `Retention pool resident` line giving the most bytes resident across them (raw slabs with reader-owned arrays, aux, output buffers and galaxy pools). Adjacent input holds at most two; gapped input holds more (see [Running Horizontal Input](#running-horizontal-input)). A vertical run retains no generation and reports `unmeasured` |

Sizes here use GB = 1e9 B. The separate allocator report under `--verbose` uses MB = 1024², so convert before comparing the two. Under MPI only rank 0 prints, and its RSS is that one rank rather than the node total.

Example debugging invocation:

```bash
./mimic --debug models/sage16/input/sage16_mini-millennium.yaml 2>&1 | tee debug.log
```

---

## How Mimic Processes a Run

Understanding the processing model helps you configure pipelines correctly and interpret what the physics modules see.

An N-body simulation's halo catalogue is organised into **merger trees**: each tree records how a z = 0 halo was assembled from smaller progenitors over cosmic time. Mimic walks these trees snapshot by snapshot. At each snapshot interval it groups galaxies into **FoF workspaces** — the current central galaxy plus any satellites in the same friends-of-friends halo system — and hands those workspaces to the physics modules. Because galaxy physics (cooling, star formation) evolves on shorter timescales than the gap between simulation snapshots, each snapshot interval can be divided into substeps (`SubSteps` in the run file; the shipped fixed-timestep SAGE configuration uses 10).

For each snapshot interval:

```text
pre_timestep runs once

for each substep:
  each modules.phases entry runs in declared order

post_timestep runs once
```

Inside a phase, Mimic groups modules by **processing mode** — the contract describing what slice of the workspace a module receives. A phase is either a *discrete* phase, whose modules use `process_full_halo`, `process_per_event` or `process_by_galaxy`, or the one optional *rate* phase, whose modules all use `process_rates`:

- `process_full_halo`: the module receives the whole FoF workspace at once. Use this for calculations that need the central and satellites together, such as infall budgets, merger clocks, and event producers.
- `process_per_event`: the module runs only when a subscribed full-halo producer emits an event (a merger, say). The module receives the event target galaxy with `ctx->active_event` set.
- `process_by_galaxy`: Mimic loops through the FoF workspace and calls the module once per galaxy. Use this for local galaxy physics such as cooling, star formation, and feedback.
- `process_rates`: the module declares conservative transfers between reservoirs (cooling from hot gas to cold gas, say) and returns their rate coefficients for a galaxy at a trial state; it never changes a galaxy itself. Mimic integrates the transfers of every `process_rates` module in the phase together across each substep, so these modules have no order. See [Rate phases](#rate-phases).

Within a discrete phase, full-halo modules always run before by-galaxy modules. Events emitted by full-halo producers are dispatched immediately to subscribed per-event consumers, preserving producer-side event ordering. YAML order is preserved within the same processing mode; it does not make a by-galaxy module run before a full-halo module in the same phase. The phases themselves run in the order listed, and the rate phase, when there is one, runs in its listed position among them.

(One shipped exception worth knowing about: `sage_satellite_stripping` runs as `process_by_galaxy` even though it mutates the FoF central through `ctx->central_galaxy`, because the by-galaxy placement is required to match SAGE's strip-then-cool timing for each satellite.)

Horizontal runs add one optional scope above the FoF workspace. After every FoF workspace of a snapshot has been processed, each module listed under `modules.post_snapshot` runs once, in YAML order, with the `process_snapshot` mode, and may update galaxy properties before that snapshot is inherited from or written. Each `process_snapshot` callback receives the processed rows (every Type 0, 1 and 2 galaxy across its FoF groups) of the current snapshot on its own task. With more than one task, the module must declare `snapshot_distribution: collective` and obtain whole-population quantities through the snapshot collectives. See [Snapshot-wide modules](#snapshot-wide-modules).

---

## Configuring Your Runs

### Run File Structure

Mimic reads the run file strictly. Keys are case-sensitive; an unknown key, at the top level or in a section, is refused at startup, as is a section that is not a block of keys (an empty section means the same as an absent one), an `output_format` other than `binary` or `hdf5`, and a text value longer than 1023 bytes. The shipped configuration is `models/sage16/input/sage16_mini-millennium.yaml`. Its top-level sections are:

```yaml
model:
  name: sage16

simulation:
  name: mini-millennium

output:
  output_filename: model
  output_directory: output/sage16-mini-millennium
  output_format: hdf5                 # binary or hdf5
  snapshot_list: [63, 37, 32, 27, 23, 20, 18, 16]

SubSteps: 10

modules:
  pre_timestep: []
  phases: {}
  post_timestep: []
  post_snapshot: []   # snapshot-wide modules, horizontal runs only
  parameters: {}
```

`post_snapshot` is optional and only the horizontal driver runs it; see [Snapshot-wide modules](#snapshot-wide-modules).

A key may appear only once in a mapping. Mimic refuses a run file, or a simulation config, that repeats a key in any mapping, at startup and naming the key, the mapping and the file (see [Troubleshooting](#runtime-issues)).

`modules.rate_integration` is optional and sets how the rate phase is integrated. The rate phase is a phase under `modules.phases` whose entries are all `process_rates`; a run has at most one, and `process_rates` anywhere else (in `pre_timestep`, `post_timestep`, `post_snapshot`, or mixed with another mode in one phase) stops the run at startup. With a rate phase and no section, every key takes its default:

```yaml
modules:
  phases:
    rates:
      - my_rate_module: process_rates
  rate_integration:
    scheme: explicit
    relative_tolerance: 1.0e-4
    absolute_tolerance: 1.0e-7
    max_steps_per_segment: 100000
    max_rejections_per_step: 30
    check_purity: false
```

| Key | Default | Allowed values | Meaning |
|---|---|---|---|
| `scheme` | `explicit` | `explicit` or `implicit` | `explicit`: third-order embedded Runge–Kutta with a positivity guard. `implicit`: first-order linearly implicit (Patankar–Euler), experimental and never the default; see "Choosing the scheme" below |
| `relative_tolerance` | `1e-4` | a number in (0, 1) | Error tolerance relative to each content |
| `absolute_tolerance` | `1e-7` | a number in (0, 1) | Error tolerance relative to a scale: the largest of the galaxy's total of the conserved quantity at the start of the segment, at the start of the step and at the trial end (floored at 1e-12 times the largest of the component's sums of that total at the same three states) |
| `max_steps_per_segment` | `100000` | an integer of at least 1 | Steps one segment (one substep of one component) may attempt, accepted and rejected |
| `max_rejections_per_step` | `30` | an integer of at least 20 | Consecutive rejections of one step before the segment fails. A segment first tries the whole segment as one step and reaches a small step through consecutive rejections; an error rejection shrinks the step to no less than a fifth, so fewer than twenty could fail a segment before its step is small enough to be accepted |
| `check_purity` | `false` | `true` or `false` | `true` runs the purity probe: at the first law evaluation of each segment every law is evaluated a second time, in reversed order, and the run fails, naming the module and transfer, if any coefficient differs in any bit or a law wrote to the scratch copy it was given. It catches laws that keep state between calls and laws that write, not every hidden read; a law must be a pure function of its row, state and time. This is how a campaign checks the laws of a real model in any build. `false` evaluates no law beyond the integrator's own |

The section is refused at startup, naming the key, when it has an unknown or non-scalar key, a value outside its range (`check_purity` accepts exactly `true` or `false`), or no rate phase to apply to; `rate_integration` is also reserved as a `phases:` name. A segment that cannot be integrated ends the run; [Rate-phase failure](#runtime-issues) describes the message and the failure file.

**Reading the tolerances.** Each reservoir and tracer entry is weighed by `absolute_tolerance` times the scale above plus `relative_tolerance` times its own content. Two consequences follow. A reservoir that drains is followed to an absolute accuracy of `absolute_tolerance` times its galaxy's segment-start total, not relatively through every decade it falls. A reservoir that holds a small fraction of its galaxy's total is held to that absolute accuracy, not to `relative_tolerance`, so its relative error can be large. Tighten `absolute_tolerance` when a small reservoir matters.

**Choosing the scheme.** Use `explicit`. The `implicit` scheme is experimental: its step control is proven on test-build fixtures only.

- It is first order, and the tolerance is not the error it delivers. The unit test of its stiff pair (`tests/unit/test_rate_implicit.c`) accepts a relative error of up to 5% at a relative tolerance of `1e-3`, where the explicit scheme's error falls with its tolerance (`tests/unit/test_rate_integrator.c` holds the explicit linear chain's error to a strict decrease, by a factor of 5 to 20 per decade of tolerance, from `1e-3` to `1e-10`).
- Its accepted-step count on a stiff transient (a fast exchange between reservoirs) does not grow with the exchange rate. The same unit test file holds the stiff pair started off its slow manifold to between 25 and 150 accepted steps per segment, the largest at most 4 times the smallest, for exchange rates of `1e3`, `1e6`, `1e9` and `1e12`, and started on its slow manifold to counts equal within one. The explicit scheme needs about the rate times the segment length divided by 1.8 steps of four law evaluations each (`tests/unit/test_rate_integrator.c` holds the stiff pair to between that count and 1.1 times it plus 10). So the implicit scheme pays for itself only when the rate times the segment length is in the hundreds or more; below that the explicit scheme is cheaper as well as far more accurate.
- It integrates an ill-posed law, such as a sink whose coefficient diverges as its donor empties, without complaint, where the explicit scheme shrinks its step until the segment fails with a named cause. This is why it is never the default.

`TimestepScheme` controls how `SubSteps` is interpreted. The default `fixed` scheme runs exactly `SubSteps` substeps per snapshot interval (`SubSteps` must be at least 1). The opt-in `dynamic` scheme treats `SubSteps` as the requested resolution per halo dynamical time, computes the central halo's `t_dyn = Rvir / Vvir`, and runs `ceil(deltaT * SubSteps / t_dyn)` substeps clamped to at least `MinDynamicSubsteps` (optional top-level key, default 1, a floor that also applies to a degenerate interval) and at most `MaxDynamicSubsteps` (optional top-level key, default 200) — a safety ceiling against pathological snapshot spacing, not a resolution target, so raise it only if it is clipping the redshift range you care about. `SubSteps`, `MinDynamicSubsteps` and `MaxDynamicSubsteps` must each be between 1 and 100,000, and `MinDynamicSubsteps` may not exceed `MaxDynamicSubsteps`. Dynamic mode therefore uses fewer substeps when a snapshot interval is shorter than the dynamical time and more when it spans many dynamical times. HDF5 master outputs record `SubSteps`, `TimestepScheme`, `MinDynamicSubsteps` and `MaxDynamicSubsteps` as attributes of `RunProperties`.

`model.name` and `simulation.name` are package names, not display labels. Mimic derives `models/<model.name>/model_properties.yaml`, `simulations/<simulation.name>/simulation_info.yaml`, and `simulations/<simulation.name>/halo_properties.yaml` from them. These package paths are not user-overridable because the executable is generated and compiled for exactly one model/simulation pair.

**A galaxy on every subhalo: `model.seed_all_subhalos`.** By default Mimic creates a galaxy only on a FoF central that inherits none from its progenitors. A subhalo that first appears in the trees as a satellite therefore starts empty, and its branch holds no galaxy until one of its descendants is a central or inherits a galaxy from another progenitor. Setting this optional key to `true` creates a galaxy on every input halo that inherits none, central or satellite, so that every resolved subhalo carries a galaxy from the first snapshot of its branch:

```yaml
model:
  name: halos-only
  seed_all_subhalos: true   # optional; default false
```

The key accepts exactly `true` or `false`; anything else is refused at startup. It works the same with vertical and horizontal input. Use it for a model that needs one galaxy per resolved subhalo, such as subhalo abundance matching; leave it off otherwise. When it is on, expect the following:

- **Unset infall values.** A galaxy created on a satellite was never a central, so its `infallMvir`, `infallVvir` and `infallVmax` hold the unset value `-1`. They stay unset if it becomes an orphan straight away, and are set only when it has become a central and is then a satellite or an orphan. In output, centrals have zero for these fields. For satellites and orphans, exclude `-1` before using them.
- **A different main branch.** A halo's galaxy comes from its `FirstProgenitor` when that halo holds one. A galaxy newly created on the `FirstProgenitor` therefore takes the main branch, and the galaxy that carried on without the setting, from another progenitor, can become an orphan (Type 2) instead. The descendant's `UniqueGalaxyID` then differs between the two runs.
- **More orphans.** Each galaxy created on a satellite whose subhalo later merges away becomes an orphan like any other, so the number of Type 2 galaxies can rise as well as the number of Type 1.
- **Replaced galaxies.** A halo that receives no galaxy from any progenitor gets a new one, whatever the reason. If a module has consumed the only galaxy of a subhalo, in a merger for example, a descendant of that subhalo may start again with a new galaxy at the next snapshot, where without the setting only a FoF central would.
- **Untested physics.** The shipped `sham` runs require this setting. Its effects on the shipped `sage16`, `sage16rate`, `sage26`, `sage26rate` and `hod` models have not been validated.

HDF5 output records the setting as the integer attribute `RunProperties/SeedAllSubhalos` = 1, in the master file and in every per-file output. With the setting off, the attribute is absent and the galaxy tables are identical to those written when the key is omitted.

`simulation.config` is optional and defaults to `simulations/<simulation.name>/simulation_info.yaml`. Add it only when a run should use an alternate simulation metadata file, such as a small test fixture with the same compiled simulation package:

```yaml
simulation:
  name: mini-millennium
  config: tests/data/test_simulation.yaml
```

The `plotting` section is optional. `mimic-plot.py` automatically layers the global plotting defaults, `models/<model.name>/plots/profiles/default.yaml`, `simulations/<simulation.name>/plot_profile.yaml`, and `models/<model.name>/plots/profiles/<simulation.name>_plot_profile.yaml` when those files exist. Use `plotting.profile` only for an additional run-specific override; the path must be repo-relative, not absolute. Inside a plot profile, `inherits` entries are resolved from the directory containing that profile, so model-local profiles should inherit neighbouring defaults by local filename, for example `inherits: [default.yaml]`.

The referenced simulation config, `simulations/mini-millennium/simulation_info.yaml`, owns tree input paths, cosmology, box size, and particle mass. Mimic's internal reference units are fixed by core metadata (`Mpc/h`, `1e10 Msun/h`, `km/s`); simulation packages declare catalog field units in `halo_properties.yaml`, and the generated reader boundary converts catalog values into that reference basis.

### The Physics Pipeline

The module pipeline is configured under `modules`. The following abbreviated example shows the phase structure only — the full set of SAGE modules and their parameter values live in `models/sage16/input/sage16_mini-millennium.yaml`, which is the authoritative shipped configuration.

```yaml
SubSteps: 10

modules:
  pre_timestep:
    - sage_reionization:              process_full_halo
    - sage_prepare_infall_budget:     process_full_halo
    # ... see models/sage16/input/sage16_mini-millennium.yaml for the full pre_timestep block

  phases:
    galaxy_physics:
      - sage_apply_infall:              process_full_halo
      - sage_calculate_cooling_budget:  process_by_galaxy
      - sage_radio_mode_heating:        process_by_galaxy
      - sage_apply_cooling:             process_by_galaxy
      # ... star formation, supernova, disk instability, quasar, starburst ...

    satellite_mergers:
      - sage_resolve_mergers_and_disruption: process_full_halo
      - sage_quasar_mode:               process_per_event
      - sage_starburst_feedback:        process_per_event

  post_timestep: []

  parameters:
    # Illustrative values only. See models/sage16/input/sage16_mini-millennium.yaml for the calibrated set.
    GlobalBaryonFraction: 0.17
    SfrEfficiency: 0.05
    # ... cooling, AGN, BH, metals, mergers ...
```

Module parameters have no global defaults in the core. A module loads and validates the parameters it needs during its `init()` function. If a required parameter is missing, startup fails before trees are processed — a few seconds, not after a long run.

#### Creating galaxy records

Most modules update galaxies the merger trees already supply. A `process_full_halo` module may also ask core to create new galaxy records, as the `hod` package does for its synthetic satellites. Core appends the created records to the FoF group when the creating module returns, so every later module, phase and substep of that snapshot sees them as ordinary galaxies, they are written beside their host's own galaxies, and the next snapshot inherits them as Type 2 orphans. Created records get a negative `UniqueGalaxyID`, deterministic for a fixed dataset and run file; tree galaxies keep their positive IDs. Nothing in a run file switches this on: a module either creates records or it does not, and a run whose modules create none is unchanged. The contract (who may create, what a created record starts as, identity, memory and the footguns) is the [Record Creation Contract](DEVELOPER-GUIDE.md#record-creation-contract) in the developer guide.

#### Rate phases

A phase under `modules.phases` whose entries are all `process_rates` is a **rate phase**. Its modules do not move gas themselves: each declares, in its `module_info.yaml`, the transfers it governs (from one reservoir to another, or to or from the outside) and returns how fast each runs, and Mimic integrates all of them as one coupled system across each substep. They are for continuous exchanges that should conserve what they move and should not depend on which module is listed first; the order of a rate phase's modules in the run file does not change the output. A run has at most one rate phase.

```yaml
modules:
  phases:
    rates:
      - test_rate_supply:    process_rates
      - test_rate_formation: process_rates
      - test_rate_feedback:  process_rates
      - test_rate_stripping: process_rates
  rate_integration:
    scheme: explicit
```

What to expect:

- **Two shipped models use it.** [`sage16rate`](../models/sage16rate/README.md) is a worked example built from `sage16`, and its [`ADAPTING.md`](../models/sage16rate/ADAPTING.md) shows how to write and check a law; [`sage26rate`](../models/sage26rate/README.md) has six of `sage26`'s processes as rate laws and the rest as stepped modules. The run files of neither are calibrated, and those of both declare a rate phase. Each has one calibrated set besides, for Millennium tree files 0 to 7 at 10 substeps, in `bench/calibrations/sage16rate-millennium-ss10.yaml` and `bench/calibrations/sage26rate-millennium-ss10.yaml`. The mode itself is proven on a model-neutral problem, posed by the test-build fixtures under `src/module_system/` (built with `make TEST_BUILD=yes`); for `sage16rate` and `sage26rate`, what has been shown is what their tests assert and the record of each one's calibration ([Rate Callback Contract](DEVELOPER-GUIDE.md#rate-callback-contract)). The mode makes no claim about any model's physics. The run files of the other model packages declare no rate phase and their output is unchanged by the mode.
- **Integration settings** live in the optional `modules.rate_integration` section ([Run File Structure](#run-file-structure) lists the keys). The default is an explicit scheme with error control that never lets a reservoir go negative; the `implicit` scheme is experimental. `check_purity: true` evaluates every law a second time in reversed order and fails the run if a coefficient differs or a law wrote to its scratch copy.
- **Conservation is checked, not assumed.** Each segment is checked to close, per conserved total, to rounding. A discrete module that changes a conserved total while a rate phase is configured must declare it (`changes_totals`) or the run stops, naming the phase, module and total; a change smaller than about 1e-12 of a total within one dispatch unit is not detected. A `post_snapshot` module is not checked.
- **Reservoirs enter a segment finite and not negative.** A reservoir or tracer that is negative or not finite when a rate segment starts ends the run before any law runs. A discrete module beside a rate phase must therefore not leave a negative rounding residue (`x -= f * x` arithmetic can); see [Rate-phase failure](#runtime-issues).
- **Failures stop the run.** A segment that cannot be integrated (a coefficient that is negative, not finite or diverges, a step or rejection budget exhausted, a total that does not close) ends the run with a message that names its cause and segment time, and the module, transfer, galaxy and entry where the cause has them, and leaves `rate_failure_task<N>.txt` in the output directory. See [Rate-phase failure](#runtime-issues).
- **Output records the integrator.** An HDF5 run with a rate phase records the settings, the declared transfers and integer step statistics ([Reading HDF5 Output](#reading-hdf5-output)); other runs record none of it.

The contract a rate module follows (the coefficient each kind of transfer returns, purity, the integration domain, mixed elapsed times) is the [Rate Callback Contract](DEVELOPER-GUIDE.md#rate-callback-contract) in the developer guide.

#### Snapshot-wide modules

`modules.post_snapshot` is an optional fixed phase for modules that need a whole snapshot at once, such as a global ranking (the shipped `sham_match_stellar_mass`) or a whole-box audit (the shipped `hod_populate`, which also uses a `post_timestep` entry). It uses the same list shape as the other phases, but every entry must be a single `module_name: process_snapshot` pair, and a module may appear in it only once:

```yaml
modules:
  post_snapshot:
    - sham_match_stellar_mass: process_snapshot
```

The shipped example is `models/sham/input/sham_micro-uchuu-ascii-horizontal.yaml`: it needs a build with `MODEL=sham SIMULATION=micro-uchuu-ascii-horizontal` and runs from the repository root. `sham_match_stellar_mass` also needs `sham_halo_history` and `sham_retire_orphans` under `pre_timestep` and `model.seed_all_subhalos: true`. Its target is the Baldry et al. (2012) stellar mass function converted to the simulation's `h`; the fixture is not a complete volume, so that run demonstrates the framework, while `sham_micro-uchuu-horizontal.yaml` applies the same target to the real 100 Mpc/h box (see the [sham package README](../models/sham/README.md)). Neither is an observational parity claim.

- It runs only under the horizontal driver: once per input snapshot (the empty, non-output and final snapshots included, whatever `SubSteps` and `TimestepScheme` say), after the snapshot's FoF sweep and before the snapshot is inherited from or written. A vertical run accepts an absent, `null` or empty (`[]`) `post_snapshot` and rejects a non-empty one at startup. All the horizontal restrictions in [Running Horizontal Input](#running-horizontal-input) still apply.
- Each callback sees the current snapshot's processed population only — no Type 3 galaxies, no raw halos without a galaxy, nothing from earlier snapshots. Its galaxy-property writes are seen by the next `post_snapshot` entry, by descendants that inherit those galaxies (across skipped snapshots too), and by the snapshot's own output.
- `process_snapshot` is not allowed in `pre_timestep`, `post_timestep` or a `phases:` entry, and FoF modes are not allowed in `post_snapshot`; `post_snapshot` is also reserved as a `phases:` name. Each of these, an unknown module, a module that does not support `process_snapshot`, and a malformed entry stop the run at startup, naming the phase or module, before any module is initialised.
- A snapshot module cannot emit or consume FoF events, and a callback that returns an error stops the run, naming the module, the snapshot and the return code; as for any failed horizontal run, no master file is left behind, and partition files of earlier snapshots that had already been finalised are kept (under more than one MPI rank, ranks killed by the abort leave their in-flight `_task###` partitions behind; see [Distributed Horizontal Runs](#distributed-horizontal-runs)).
- HDF5 output records each entry in `RunProperties/EnabledModules` with phase `post_snapshot` and mode `process_snapshot`, after the FoF-phase rows. A run without snapshot modules records exactly the rows it did before.

### Configuration Recipes

**Physics-free mode** writes halo-tracking output without galaxy physics — useful for testing your input trees or for halo-only science. For normal use, prefer the shipped `halos-only` package:

```bash
make MODEL=halos-only SIMULATION=mini-millennium
./mimic models/halos-only/input/halos-only_mini-millennium.yaml
```

An empty module pipeline runs core halo tracking inside any model package. The population is that of the shipped `halos-only` configuration only with the same input and the same `model.seed_all_subhalos`, which the `sham` run files set to `true` and the `halos-only` ones leave at its default, `false`. Replace the run file's `modules` section with:

```yaml
modules:
  phases: {}
  parameters: {}
```

**Populate halos with a halo occupation distribution** using the `hod` package. The fixture run file (`models/hod/input/hod_micro-uchuu-ascii-horizontal.yaml`) demonstrates the framework on the small committed fixture; the real-box run file applies the published Zheng, Coil & Zehavi (2007) `Mr < -20` parameters to the 100 Mpc/h micro-Uchuu box:

```bash
make MODEL=hod SIMULATION=micro-uchuu-horizontal
./mimic models/hod/input/hod_micro-uchuu-horizontal.yaml
```

Satellites are created records. The output keeps every FoF scaffold row, so select the sample with `HODGhost == 0`. All ten parameters are run-file parameters (five occupation: `HODLogMmin`, `HODSigmaLogM`, `HODLogM0`, `HODLogM1`, `HODAlpha`; four concentration: `HODConcA`, `HODConcLogMpivot`, `HODConcB`, `HODConcC`; and the integer seed `HODSeed`); the fit's halo mass definition and cosmology differ from the catalogue's, so read the [hod README](../models/hod/README.md) caveats before drawing scientific conclusions. The vertical driver can run it too, on a package whose identity space fits (`models/hod/input/hod_mini-millennium.yaml`).

**Rank-match halos to an observed stellar mass function** using the `sham` package, with a run file that assigns stellar masses by matching the rank of each candidate's peak maximum circular velocity (`ShamVpeak >= 80 km/s`) to the Baldry et al. (2012) mass function, rescaled to the simulation's `h`:

```bash
make MODEL=sham SIMULATION=micro-uchuu-horizontal
./mimic models/sham/input/sham_micro-uchuu-horizontal.yaml
```

It writes one output epoch (snapshot 49) while accumulating peak history over every processed snapshot, and the matching runs under the horizontal driver only. Select the sample with `ShamGhost == 0`. The result is a recovery of the target by construction, within the limits under Scientific Status of the [sham README](../models/sham/README.md), not an observational parity claim.

**Disable a module** by removing or commenting its line, and remove from `modules.parameters` the keys that only it read: Mimic refuses a parameter that no configured module reads ([Troubleshooting](#runtime-issues)). Check the surrounding modules before doing this: many SAGE modules pass transport properties to later modules in the same phase (e.g. `sage_calculate_supernova_feedback` computes masses that `sage_apply_star_formation_supernova` commits). The core carries orphans forward until a module retires them: a galaxy inherited from a halo that is not its descendant's main progenitor becomes an orphan (`Type` 2), while a branch without a descendant simply ends. Only a module can remove an orphan, by setting its `Type` to 3 (merged, disrupted or retired). A SAGE pipeline without the merger-resolution module (`sage_resolve_mergers_and_disruption` in `sage16`, `sage26_resolve_mergers_and_disruption` in `sage26`) and without the `process_per_event` entries that consume its events therefore keeps its orphans, so galaxy counts and any statistic taken over all galaxies include them. Other packages can have their own retirement rules.

```yaml
modules:
  phases:
    galaxy_physics:
      - sage_calculate_star_formation: process_by_galaxy
      # - sage_calculate_supernova_feedback: process_by_galaxy
      - sage_apply_star_formation_supernova: process_by_galaxy
```

**Write every snapshot** by omitting `snapshot_list` or leaving it empty:

```yaml
output:
  snapshot_list: []
```

**Add a snapshot** by adding the snapshot number to `snapshot_list`:

```yaml
output:
  snapshot_list: [63, 37, 32, 27, 23, 20, 18, 16, 12]
```

**Override simulation input defaults** by adding an `input` section to your run file. `simulation_info.yaml` defines the defaults for a simulation (e.g. which tree files to process); any `input` keys present in the run file take precedence. This lets you control a run entirely from one file without touching the shared simulation config:

```yaml
# In your model-local run file (e.g. models/sage16/input/sage16_mini-millennium.yaml)
# Processes only file 0 regardless of what simulation_info.yaml sets for last_file
input:
  first_file: 0
  last_file: 0
```

`simulation_info.yaml` may also define catalogue-scale output chunking defaults with `output.target_file_size_mb` and `output.forests_per_file`. A run file can override those two keys in its own `output:` section. Output destination, format, and snapshot list remain run-file settings.

**Run with MPI** after building with MPI support — Mimic parallelizes over tree files:

```bash
make USE-MPI=yes
mpirun -np 4 ./mimic models/sage16/input/sage16_mini-millennium.yaml
```

Under more than one rank every log line carries a `task <n>:` prefix, run metadata is written once by rank 0, and a fatal error on any rank ends the whole job instead of leaving the other ranks waiting. A vertical run marks each partition in flight with a `<basename>_<NNN>.inflight` file in the output directory from just before its files are created until they are closed, so a completed partition has no marker; `--skip` redoes any partition whose marker exists, which covers the partitions an aborted multi-rank run or a killed process left mid-write. A horizontal run distributes differently (by forest, not by tree file); see [Distributed Horizontal Runs](#distributed-horizontal-runs).

For balanced work, choose a rank count that divides `last_file - first_file + 1`.

**Resume an interrupted run** with `--skip`, which leaves completed output files in place and redoes any partition still marked in flight:

```bash
./mimic --skip models/sage16/input/sage16_mini-millennium.yaml
```

---

## Choosing Model and Simulation Packages

Both halves of a Mimic run are interchangeable packages. **Model packages** live under `models/`, and each one is self-documenting: its README describes the scientific scope, module pipeline, parameters, and references, and its `input/` directory holds ready-to-run configurations. **Simulation packages** live under `simulations/` and wrap a merger-tree catalogue with its cosmology, units, and snapshot list. The workflow in this guide applies to every *runnable* combination equally — including packages you build yourself.

All seven horizontal packages read version 3. `shin-uchuu-ascii-horizontal` runs the Shin-Uchuu catalogue's production dataset, the legacy version 2 conversion migrated to version 3 and then cut so that every forest is partitioned into its z = 0 FoF groups; it is forest-blocked, so the driver accepts distribution and chunking for it, and its README records how it was made, the chunked production run and the subset-scale distributed and chunked identity. `micro-uchuu-ascii-horizontal` reads version 3 like the five below: it is the same micro-Uchuu catalogue as `micro-uchuu-ascii`, converted from Consistent-Trees ASCII to forest-blocked horizontal HDF5 and read by the horizontal driver. It is runnable like any other package, with its own shipped run files (`models/halos-only/input/halos-only_micro-uchuu-ascii-horizontal.yaml`, `models/sage16/input/sage16_micro-uchuu-ascii-horizontal.yaml`); see [Running Horizontal Input](#running-horizontal-input) for what is different about it. Five more horizontal packages read version 3 data from the other two source routes — `mini-millennium-horizontal`, `micro-uchuu-horizontal`, `micro-uchuu-hdf5-horizontal`, `millennium-horizontal` and `mini-uchuu-horizontal` — and [Running Horizontal Input](#running-horizontal-input) lists exactly which models and file ranges each has been validated for. A package is runnable when a run file pairs it with a model under `models/<model>/input/`.

The vertical packages read forest-ordered files, one forest at a time. `shin-uchuu` is the vertical package of the cut Shin-Uchuu trees, the same trees as the production dataset of `shin-uchuu-ascii-horizontal`, written as L-Halo binary files by `convert/mimic-convert/write_vertical_trees.py` (`simulations/shin-uchuu/README.md` gives the conversion); a vertical run on it and a horizontal `shin-uchuu-ascii-horizontal` run compute the same `UniqueGalaxyID` for a galaxy born on the same source halo, and inherited galaxies retain their IDs. A vertical `sage16` run on the production dataset (361 files) under `mpirun -np 4` gives galaxies bitwise identical to the cut horizontal run; over the cut Shin-Uchuu subset, `halos-only` and `sage16` give bitwise identical galaxies against the horizontal run, with fixed and dynamic timesteps. No `hod` run and no matching run of `sham` is available on this package, and no run of `sham`'s history modules has been made on it.

To run any runnable pairing, build for it and use the matching run file:

```bash
make MODEL=<model> SIMULATION=<simulation>
./mimic models/<model>/input/<run_file>.yaml
```

For example, [sage16](../models/sage16/README.md) is the default complete galaxy-formation model, [sage16rate](../models/sage16rate/README.md) is a worked example of the rate mode built from `sage16`, whose run files are not calibrated, with one calibrated set for Millennium tree files 0 to 7 at 10 substeps in `bench/calibrations/sage16rate-millennium-ss10.yaml` (see its [adapting guide](../models/sage16rate/ADAPTING.md)), [sage26](../models/sage26/README.md) implements SAGE26, a major update to the SAGE model, [sage26rate](../models/sage26rate/README.md) has part of `sage26` as rate laws, whose run files are not calibrated, with one calibrated set for the same trees and step count in `bench/calibrations/sage26rate-millennium-ss10.yaml`, [sham](../models/sham/README.md) measures halo histories under either driver and can match stellar masses, black hole masses or both under the horizontal driver, [hod](../models/hod/README.md) populates halos with a halo occupation distribution by creating its satellite galaxies at run time, and [halos-only](../models/halos-only/README.md) is the no-galaxy-physics package for exploring the dark-matter halo catalogue. Check `models/` for the current list, and each package's README before drawing scientific conclusions from it.

Swapping the simulation under a fixed model is a workflow in its own right, not just a configuration detail: develop and calibrate on a small box, then rerun the identical physics on a larger volume for production statistics, or across catalogues with different resolutions or cosmologies to test how robust your conclusions are to the input simulation. The shipped [mini-Millennium package](../simulations/mini-millennium/README.md) is the small working example, and a [full Millennium package](../simulations/millennium/README.md) is provided for users with access to the complete tree data — check `simulations/` for the current list. Adding your own simulation is a developer task — see [Adding a New Simulation](DEVELOPER-GUIDE.md#adding-a-new-simulation).

---

## Working With Your Catalogue

### Input Tree Formats

Mimic separates the on-disk reader format from the processing driver. The input merger-tree format is set by `input.tree_type`. It normally lives in the simulation package's `simulation_info.yaml` (it is a property of the catalogue), but like any `input` key it can be overridden per run. The value names a format, not a simulation — the same reader serves any catalogue written in that format:

| `tree_type` | Format | Build |
| --- | --- | --- |
| `lhalo_binary` | LHaloTree binary (Springel et al.) | any |
| `lhalo_hdf5` | LHaloTree HDF5 (per-tree `tree_NNN/<field>` groups) | HDF5 build |
| `consistent_trees_ascii` | Consistent-Trees / Rockstar ASCII (`forests.list` + `locations.dat` + `tree_i_j_k.dat`) | any |
| `consistent_trees_hdf5` | Consistent-Trees forests-HDF5 (uchuutools) | HDF5 build |
| `horizontal_hdf5` | Horizontal HDF5, one `snapshot_NNN.h5` file per snapshot | HDF5 build |

The HDF5-based readers are only available when Mimic is built with HDF5 (the default; see [Build Options](#build-options)). Selecting one in a `USE-HDF5=no` build stops with a clear configuration error.

The first four formats are forest-ordered and feed the vertical driver. `horizontal_hdf5` is the one horizontal format, read by a separate reader family; its on-disk contract is [`convert/mimic-convert/HORIZONTAL-HDF5-FORMAT.md`](../convert/mimic-convert/HORIZONTAL-HDF5-FORMAT.md), which specifies `format_version = 3`, the only supported version (version 2 is retained there as history). The reader accepts version 3 only and rejects every other version. The committed test fixtures of `shin-uchuu-ascii-horizontal` and `micro-uchuu-ascii-horizontal` are version 3 datasets converted from a small synthetic Consistent-Trees ASCII source, and `mini-millennium-horizontal` ships a version 3 example of its own. See [Producing Horizontal Input](#producing-horizontal-input) for how such datasets are made. Its driver runs the reader's open-time checks on every snapshot file before processing any halo data, and link and range checks as each slab loads (see `input.processing_order` below and [Running Horizontal Input](#running-horizontal-input)).

`input.tree_name` is reader-specific — each reader decides what the value means, so it is not a general filename pattern. `lhalo_binary` is the prefix before the numbered file suffix (`tree_name.<file_number>`). `consistent_trees_ascii` and `consistent_trees_hdf5` are literal filenames under `input.simulation_dir`, including any extension. `lhalo_hdf5` uses explicit HDF5 filenames: for one file, set `tree_name` to that filename; for multiple files, include a `%d` file-number placeholder, for example `trees_063.%d.hdf5`. `horizontal_hdf5` fixes its filename convention in the format itself and therefore accepts exactly the literal `snapshot_%03d.h5` — any other value, including `snapshot_%d.h5`, is rejected at startup with a message naming the accepted literal.

The `consistent_trees_hdf5` reader keeps memory bounded while reducing HDF5 call overhead: it caches chunk-range `ForestInfo`, keeps per-file field handles open for the partition lifetime, and reads normal forests through a fixed 128 MiB per-rank slab window. This is an internal reader detail, not a run-YAML option.

The processing driver is selected separately with `input.processing_order`. It defaults to `vertical`, so existing run files and simulation packages do not need to set it. The other accepted value is `horizontal`. Startup validation checks the two keys against each other: every reader declares the one driver it feeds, and a mismatched pair — say `horizontal_hdf5` with `vertical`, or `consistent_trees_ascii` with `horizontal` — is a configuration error naming both. A correctly paired `horizontal` run gets through configuration — reader resolution, the reader/order check, the `tree_name` literal, the identity-multiplier rules, and the two horizontal-specific rejections below — and then the horizontal driver opens its dataset and runs the reader's open-time checks before processing anything: structure, headers, `scale_factor` and physical-value agreement with the package, identity bounds and, for version 3, `/schema` against the package. Link and range checks run as each slab loads. Chain topology, `SourceHaloID` order and `Len ≥ 0` are producer obligations, checked by the converter's validation battery and not re-checked at run time; the run aborts on any violation it detects ([V3 Validation Requirements](../convert/mimic-convert/HORIZONTAL-HDF5-FORMAT.md#v3-validation-requirements)).

```yaml
input:
  tree_type: lhalo_binary          # reader format
  processing_order: vertical       # processing driver; optional default
```

### Running Horizontal Input

A `horizontal` run works like any other run — build for the package, point `./mimic` at its run file — with two deliberate restrictions, both enforced at configuration, before any snapshot file is opened:

- **HDF5-only output.** `output.output_format: binary` is rejected with a message stating horizontal runs are HDF5-only; the binary writer's per-tree header has no meaning for snapshot-major output.
- **No `--skip`.** Resume is not supported for horizontal runs; `--skip` is rejected at configuration rather than silently ignored.

A large horizontal run can be spread across MPI ranks or swept in chunks to cut its memory; see [Distributed Horizontal Runs](#distributed-horizontal-runs) and [Chunked Horizontal Runs](#chunked-horizontal-runs).

Only a horizontal run can run [snapshot-wide modules](#snapshot-wide-modules) (`modules.post_snapshot`); these restrictions hold for it unchanged.

```bash
make MODEL=halos-only SIMULATION=micro-uchuu-ascii-horizontal
./mimic models/halos-only/input/halos-only_micro-uchuu-ascii-horizontal.yaml
```

**Version 3 input.** A version 3 dataset keeps descendant links that skip snapshots, int64 row indices, and each source's native payload units, which each file declares in its `/schema` group. At open the reader checks that `/schema` against your package's compiled `halo_properties.yaml` — type, units and `h_convention` of every field the package declares — and stops on any disagreement, so a package that labels mass `1e10 Msun/h` against a file whose `/schema` says `Msun/h` (a 10¹⁰ unit mismatch) is a startup error rather than a silent result. The check compares declared labels only: values that are mis-scaled under correct labels are not detected at run time. That is why there is **one simulation package per simulation and source format**: `micro-uchuu-horizontal` (L-Halo binary, mass in `1e10 Msun/h`) and `micro-uchuu-hdf5-horizontal` (forests-HDF5, mass in `Msun/h`) are two packages for one simulation. Each package's `snapshots/` is a local link to a dataset you convert yourself; its README gives the conversion command.

Mimic can read any conforming version 3 dataset paired with a simulation package whose declarations match its `/schema`, but a route counts as supported only where its horizontal output has been shown bitwise identical, per `UniqueGalaxyID`, to the vertical reader of the same source format over the same files (Shin-Uchuu's full catalogue cannot run vertical, so its row rests on the evidence it states instead). The authoritative table, with its evidence, is [V3 Runtime Support](../convert/mimic-convert/HORIZONTAL-HDF5-FORMAT.md#v3-runtime-support) in the format specification; it is reproduced here:

| Package | Source data | Validated for |
| --- | --- | --- |
| `mini-millennium-horizontal` | complete real data, with 29,291 gapped `Descendant` links | `halos-only`, `sage16` and `sage26`, fixed and dynamic timesteps |
| `micro-uchuu-horizontal` | complete real data (L-Halo binary) | `halos-only`, fixed and dynamic timesteps |
| `micro-uchuu-hdf5-horizontal` | complete real data (forests-HDF5) | `halos-only`, fixed and dynamic timesteps |
| `millennium-horizontal` | complete real data (all 512 files), with 15,026,757 gapped `Descendant` links | `halos-only`, fixed and dynamic timesteps |
| `mini-uchuu-horizontal` | complete real data (all 128 files) | `halos-only`, fixed and dynamic timesteps |
| `micro-uchuu-ascii-horizontal` | complete real data (Consistent-Trees ASCII) | `halos-only` and `sage16`, fixed and dynamic timesteps |
| `shin-uchuu-ascii-horizontal` | complete real data by migration of its version 2 conversion; the package's dataset is the cut one | `sage16` on the uncut dataset against the version 2 run (fixed timestep); `halos-only` and `sage16`, fixed and dynamic timesteps, on the vertical-against-horizontal gate over the Shin-Uchuu subset (recorded; the gate is kept on the `shin-uchuu/ascii-validation` branch) |

Nothing else is claimed: no `sage16` result outside mini-Millennium, micro-Uchuu ASCII and Shin-Uchuu, no vertical parity over the full Shin-Uchuu catalogue, no `hod` or `sham` identity on either production dataset, and no equality between packages built from different source formats. **Full Uchuu is not claimed**: its largest snapshot cannot be held in memory as a whole slab on any host this project has. [Chunked sweeps](#chunked-horizontal-runs) (`input.forest_chunks`) now bound a run's memory by a chunk of that slab rather than the whole of it, but full Uchuu stays unclaimed because it is storage-bound before it is memory-bound, and its largest forest bounds any chunk.

`make MODEL=<model> SIMULATION=<horizontal package> tests-unit` and `tests-integration` run on each horizontal package's committed fixture data (except `micro-uchuu-hdf5-horizontal`, whose run-file tests skip until it has a fixture); a fixture run is evidence that the package's schema, reader and driver work, not a scientific result, and a scientific claim for a route rests on its parity gate.

**Retained generations and memory.** The horizontal driver keeps each snapshot's generation — its raw slab, processed halos, output buffer and galaxies — until every later snapshot that one of its halos names as a descendant has been processed, then releases it. For adjacent input (version 3 datasets whose headers say `links_adjacent = 1`) that means at most two generations at once, the current snapshot and the previous one. A dataset with skipped-snapshot links holds a generation across the snapshots its descendants skip: mini-Millennium holds at most three, because its longest descendant span is 2. The run memory profile's `R` lines report the most generations and bytes held at once. A run's memory need therefore follows its widest snapshots and longest gaps, not its total halo count; the whole-simulation `halos-only` parity-gate runs held at most 33.5 GB (Millennium, whose largest snapshot holds 18.6 million halos) and 47.1 GB (mini-Uchuu, 39.8 million halos) in the retention pool.

**`input.retention_memory_ceiling_mb`** is an optional ceiling on that retention, in whole MB (1 MB = 1024² B). Before the driver allocates a snapshot's generation it computes the bytes the generation needs, from its halo count and the structure widths, adds what is already retained, and stops the run — naming the snapshot, the bytes required and the ceiling, and that `input.forest_chunks` (or more MPI ranks) is the way to hold fewer rows at once — if the total would exceed the ceiling. A total exactly at the ceiling is accepted.

```yaml
input:
  retention_memory_ceiling_mb: 16384   # optional; horizontal runs only; omit for no ceiling
```

- It must be a positive whole number; zero, negative, fractional and non-numeric values are rejected at configuration. Omit the key for no ceiling.
- It is rejected for vertical runs, which retain no generation.
- It bounds only what is admitted to the retention pool: the struct-width payload of each generation (its figure can undercount real allocations by a few bytes of allocator rounding). It does **not** bound output buffers and galaxy pools growing during a snapshot's sweep (the driver warns once if that growth takes the pool past the ceiling), the driver's run-wide workspace, scratch memory a `post_snapshot` module allocates during its callback, or process RSS. Plan a large run against peak RSS, not against this key.
- Under `mpirun` with more than one rank it applies **per rank**: each rank compares its own rows' footprint with the ceiling. Under `input.forest_chunks` it applies **per chunk**: each chunk's pool is compared with it.

**Reading horizontal-run output.** A horizontal run's HDF5 output differs from a vertical run's in a few specific, deliberate ways:

- Each `Snap%03d/Galaxies` group carries no `Ntrees` attribute and no `TreeHalosPerSnap` dataset — they are omitted entirely (absent, not zero or empty), because a horizontal run has no per-tree structure to report.
- `TotHalosPerSnap` is still the per-snapshot galaxy-count attribute, but stored as `int64` rather than `int` — the same widened type a vertical run's output now carries too.
- A horizontal run writes one HDF5 partition file per requested output snapshot, named by that snapshot's number zero-padded to at least three digits (`model_<snapnum>.hdf5`, `%03d`-formatted — e.g. snapshot 5 is `model_005.hdf5` — filenames stay self-describing even for an unsorted `output.snapshot_list`), plus the master `<basename>.hdf5`. Each partition file holds exactly one `Snap%03d` group: its own. The master creates one `Snap%03d` group per requested output snapshot, each holding a single `File%03d` subgroup whose external link resolves into that snapshot's own partition file, and no per-tree table. Under more than one MPI rank the partitions and master links are per `(snapshot, rank)`; see [Distributed Horizontal Runs](#distributed-horizontal-runs) below.
- `RunProperties/Version/hdf5_format_version` reads `1.2`.

Everything else in [Reading HDF5 Output](#reading-hdf5-output) below applies unchanged.

**`simulation.unique_galaxy_id_multiplier`** sets the forest multiplier in the galaxy identity encoding `UniqueGalaxyID = halonr + multiplier × (forestnr_global + 1)`. It is optional, must be positive, and defaults to the compile-time `TREE_MUL_FAC` (10⁹, in `src/include/constants.h`). It belongs with the catalogue in `simulations/<name>/simulation_info.yaml` and may be overridden in a run file; a value declared in the package survives a run file that omits the key. Raising it is how a catalogue whose largest forest holds ≥10⁹ halos stays encodable. **Both processing orders honour the configured value.** Every identity helper takes the multiplier explicitly, and the Consistent-Trees readers guard their forest sizes against the same value, so raising it really does raise the forest size a run accepts. Every HDF5 output file records the value it used as the `RunProperties/UniqueGalaxyIDMultiplier` attribute — in per-file outputs and in the master file — so ids can always be decomposed back into `(halonr, forestnr_global)`. For horizontal configurations the reader also bounds-checks the value against the dataset's own recorded forest count and maximum halo rank, as part of `open_run`'s dataset validation on every horizontal run. What a run enforces at startup for the value itself, on either processing order, is only that it is positive.

```yaml
simulation:
  name: micro-uchuu-ascii-horizontal
  unique_galaxy_id_multiplier: 1000000000   # optional; default TREE_MUL_FAC (10^9)
```

The two Consistent-Trees readers enumerate output chunks from forest ranges, then assign those chunks across MPI tasks. Output file ids are chunk ids, independent of `NTask`, so serial and MPI runs produce the same chunk layout. Two optional `input` keys tune HDF5 chunk-cost estimation; both are ignored by the L-Halo readers, and `forest_distribution_scheme` is honoured only by `consistent_trees_hdf5` (the ASCII reader cannot know per-forest halo counts before loading, so its chunk costs are uniform):

```yaml
input:
  forest_distribution_scheme: uniform   # uniform | linear | quadratic | exponent | generic_power
  exponent_forest_dist_scheme: 0.7      # exponent for the exponent/generic_power schemes
```

`uniform` (the default) gives every task an equal number of forests. The other schemes weight by per-forest halo count to balance work — `linear` by `nhalos`, `quadratic` by `nhalos²`, `exponent` by `nhalos` raised to the integer part of `exponent_forest_dist_scheme` (repeated multiplication, so a fractional value is truncated), and `generic_power` by `pow(nhalos, exponent_forest_dist_scheme)` (fractional exponents allowed) — so tasks receive a comparable total halo load rather than a comparable forest count.

### Distributed Horizontal Runs

A large horizontal run can take too long, or need more memory per process than one machine or cluster node offers. Built with MPI and launched under `mpirun`, the run splits the catalogue by forest: each rank processes its own contiguous range of forests and holds only those forests' rows of each snapshot, cutting both wall-clock time and per-process memory. The run file is unchanged, and the galaxies are bitwise identical to a serial run's (checked at 1, 2, 3, 4 and 8 ranks by `make tests-distributed`).

```bash
make MODEL=sage16 SIMULATION=micro-uchuu-horizontal USE-MPI=yes
mpirun -np 4 ./mimic models/sage16/input/sage16_micro-uchuu-horizontal.yaml
```

On the 100 Mpc/h micro-Uchuu box this run took 11 s against 41 s for the serial build it replaced, and its largest rank peaked at under a third of the serial run's memory (single runs on one macOS host).

- **Which datasets qualify.** Forest-blocked version 3 datasets: those converted from any of the three source routes (L-Halo binary, Consistent-Trees forests-HDF5 or Consistent-Trees ASCII), which covers all seven shipped version 3 packages. A version 3 dataset whose rows are not grouped by forest is refused at startup (the driver checks the data; an ASCII dataset converted before the forest-rank identity convention is the usual case, and reconverting it with the current converter fixes it); run it with one rank and `forest_chunks: 1`.
- **Output.** Every rank writes one partition per output snapshot, `<basename>_<snapnum>_task<rank>.hdf5` (for example `model_049_task002.hdf5`), and rank 0 writes the master, which links them all; a rank with no galaxies at a snapshot still writes its empty partition, and `RunProperties/NCores` records the rank count. The plotting tools read the master unchanged. With one rank the file names are a serial run's.
- **Memory is per rank.** `input.retention_memory_ceiling_mb` applies to each rank's own rows. Only rank 0 prints the memory profile and another rank can peak higher, so measure each one, for example `mpirun -np 4 /usr/bin/time -l ./mimic <run file>` (`/usr/bin/time -v` with GNU time on Linux).
- **Snapshot-wide modules.** With `NTask > 1`, every `post_snapshot` module must declare `snapshot_distribution: collective`. The shipped `sham_match_stellar_mass`, `sham_match_black_hole_mass` and `hod_populate` do. A `serial_only` module requires one task.
- **The floor.** A forest is never split, so no rank holds less than the largest forest's rows of the widest snapshot: 1.6% of it on micro-Uchuu, which therefore splits nearly linearly, but [62% on Shin-Uchuu's uncut dataset](../simulations/shin-uchuu-ascii-horizontal/README.md#largest-forest-in-the-widest-slab), which no rank count could have brought onto a small-memory host. The production dataset cuts that forest (every forest is partitioned into its z = 0 FoF groups), so its largest forest peaks at 3,415,844 rows and a one-task, 128-chunk `sage16` run on it peaked at 6.170 GB, a Mac measurement under `MallocLargeCache=0` that is a proxy for the 16 GiB laptop class and becomes the laptop acceptance only when a laptop of that class runs it.
- **Failures.** A fatal error on any rank ends the whole job, and ranks killed by the abort can leave their in-progress `_task###` partitions behind. Delete the run's output before rerunning.

A vertical run also runs under `mpirun`, split by tree file rather than by forest (see [Configuration Recipes](#configuration-recipes)). [`make tests-distributed`](../tests/README.md) checks an MPI installation against the committed fixture without any real dataset; the design is in the Developer Guide's [Distributed operation](DEVELOPER-GUIDE.md#distributed-operation).

### Chunked Horizontal Runs

A horizontal run's memory follows the widest snapshot in the catalogue, which may not fit on your machine. `input.forest_chunks: G` divides the forests into `G` contiguous chunks and runs every snapshot once per chunk, holding only one chunk's rows at a time: peak memory follows the widest chunk instead of the widest snapshot, wall-clock barely changes, no MPI build is needed, and the output files and galaxies are identical to an unchunked run's (checked at `forest_chunks` 2, 3 and 8).

```yaml
input:
  forest_chunks: 8   # optional; horizontal runs only; omit for one chunk
```

On the micro-Uchuu box, `forest_chunks: 8` cut a `sage16` run's working set from 0.70 to 0.10 GB (measured with `MallocLargeCache=0`; see below), and with the default allocator wall-clock stayed within 6% of the unchunked run's (single runs on one macOS host).

- **Which datasets qualify.** The same forest-blocked version 3 datasets as [distributed runs](#distributed-horizontal-runs), from any of the three routes.
- **Which models can chunk.** Any pipeline without a `modules.post_snapshot` phase, such as `halos-only` and `sage16`. A chunk never holds a whole snapshot, so `post_snapshot` with `forest_chunks` above 1 is rejected at configuration: the matching modules of `sham`, and `hod` with its whole-box audit configured, need `forest_chunks: 1`. Distribute them over MPI ranks instead.
- **With MPI.** Chunks compose with ranks: each rank divides its own forests into `G` chunks, so per-process memory follows the widest chunk on any rank. Ranks cut wall-clock and per-process memory but not the job's total; chunks cut memory alone, per process and in total.
- **Choosing `G`.** Run with `--verbose`: each `Snapshot N generation needs X B for K halos` line gives the chunk being swept, and the final `Retained at most ...` line gives the largest retention over all chunks; the `Partition task t chunk c:` lines show the cuts. Pick `G` so that figure, with headroom for the growth the ceiling does not count, fits your host, and set `input.retention_memory_ceiling_mb` so a wrong guess stops the run before it allocates. The [same floor](#distributed-horizontal-runs) applies: no `G` brings a process below its largest forest's rows.
- **Measuring on macOS.** The default allocator keeps freed large blocks mapped, so `/usr/bin/time -l` can report several times the working set. Prefix the run with `MallocLargeCache=0` to measure the working set itself.
- **Failures.** A partition is final only after the last chunk has written to it, so a failed chunked run can leave several partitions incomplete. Delete the run's output before rerunning.

How chunks are cut, swept and appended to the output is in the Developer Guide's [Chunked sweeps](DEVELOPER-GUIDE.md#chunked-sweeps).

### Producing Horizontal Input

Horizontal input is produced offline, once, by the converter under `convert/mimic-convert/` from the forest-ordered tree formats Mimic already reads. The shipped horizontal packages are set up for datasets that have already been converted, and each package README records the command that made its dataset, so most users never run the converter except to reproduce one of those datasets or to bring a new simulation to the horizontal driver. `convert_trees.py` is the one converter: it writes `format_version = 3` from L-Halo binary, Consistent-Trees forests-HDF5 and Consistent-Trees ASCII trees. Which version 3 routes are validated to run is the [V3 Runtime Support](../convert/mimic-convert/HORIZONTAL-HDF5-FORMAT.md#v3-runtime-support) table, summarised in [Running Horizontal Input](#running-horizontal-input) above.

For commands, profiles and what each conversion covers, see the converter manual [`convert/mimic-convert/README.md`](../convert/mimic-convert/README.md); for bringing a new simulation to the horizontal driver, see [Converting Trees to Horizontal Input](DEVELOPER-GUIDE.md#converting-trees-to-horizontal-input) in the Developer Guide.

### Output Formats

Select the output format in the run file:

```yaml
output:
  output_format: hdf5   # or binary
```

HDF5 is self-documenting and portable — field names, units, and run provenance travel inside the file. Binary is compact and fast; Mimic writes `metadata/output_schema.json` beside every run so binary readers can reconstruct the exact record layout used by that executable. The bundled `example_Mvir_Len_plot.py` in each output directory is a ready-to-run Python example configured for the exact output that was just written. If you move or sync binary outputs elsewhere, keep the `metadata/` directory with them.

Consistent-Trees chunked output is configured with two optional output keys. `target_file_size_mb` is a soft size target in MiB (1024² bytes) for HDF5 chunk planning and defaults to 4096 (4 GiB). The planner estimates chunk size from input halo counts, so processed output can be larger when model physics creates orphans or when HDF5 compression and metadata change on-disk size. `forests_per_file` defaults to 0, which means derive chunks from `target_file_size_mb`; when set above 0, it gives an exact deterministic forest count per output chunk. These keys may live in `simulation_info.yaml` when the catalogue size requires a shared default across models, and the run file can override them. ASCII Consistent-Trees catalogues cannot estimate chunk sizes from `target_file_size_mb`, so `consistent_trees_ascii` requires `forests_per_file > 0` before processing starts. Existing chunks are resumable with `--skip`: a chunk whose output files all exist and that carries no in-flight marker is skipped, and a chunk still marked in flight is redone. The only partial chunk `--skip` refuses is a binary one (one file per output snapshot) found with some of its files present and no in-flight marker; the run stops with a message naming the partition.

```yaml
output:
  target_file_size_mb: 4096  # soft target in MiB (4 GiB)
  forests_per_file: 0        # 0 = derive from target_file_size_mb
```

### Units and Schema

The output schema is generated at build time from three property metadata files:

- `src/core/core_properties.yaml` for halo-tracking properties
- `simulations/<simulation>/halo_properties.yaml` for catalogue halo properties
- `models/<model>/model_properties.yaml` for galaxy/model properties

The generated executable, output record layout, HDF5 field metadata, and validation ranges are therefore model-and-simulation specific. Each property declares its output unit label, initialization behaviour, output conversion, and whether it is written at all. HDF5 output includes a `FieldMetadata` table (under `RunProperties`, once per file) so analysis code can inspect field names, units, and descriptions directly from the file.

For the shipped mini-Millennium/sage16 configuration, common output conventions are:

| Quantity | Typical unit label | Examples |
| --- | --- | --- |
| Mass | `1e10 Msun/h` | `Mvir`, `StellarMass`, `ColdGas` |
| Length | `Mpc/h` | `Rvir`, `Pos`, `DiskScaleRadius` |
| Velocity | `km/s` | `Vvir`, `Vmax`, `Vel` |
| Rates | `Msun/yr` or `log10(erg/s)` | `StarFormationRate`, `Cooling`, `Heating` |
| Time | `Myr/h` or `Gyr/h` | `dT`, `TimeOfLastMajorMerger` |

Do not assume these lists are universal for every model. Treat the property metadata and HDF5 `FieldMetadata` as the source of truth.

**Per-snapshot array properties.** A property of type `float_per_snapshot` or `double_per_snapshot` is one column of N values per galaxy, as `sage26`'s four history arrays (`SFHMassDisk`, `SFHMassBulge`, `MHMetalsDisk` and `MHMetalsBulge`) are. Mimic has three things called a snapshot list, and only the first fixes N:

- The simulation package's scale-factor list, `input.snapshot_list_file` in its `simulation_info.yaml`. N is the number of entries in it, fixed when the code is generated: 64 for the Millennium packages, 50 for the Uchuu packages and 70 for the Shin-Uchuu packages.
- A run file's own `input.snapshot_list_file`, which overrides that path for one run. It never sets N; at start-up Mimic compares the entries of the run's scale-factor list with N and refuses a run whose list is longer (see Troubleshooting).
- `output.snapshot_list`, which selects the snapshots written. It has no bearing on N: every written galaxy carries all N elements.

Element `s` of an array belongs to snapshot number `s`, counted from 0 as the scale-factor list is. An element for a snapshot the galaxy has not reached holds the property's initial value (`init_value`: 0 for the `sage26` histories), and so does every element past the last snapshot of a run whose scale-factor list is shorter than N. A galaxy carries its whole array from progenitor to descendant. An array costs `N × 4` bytes per galaxy for a `float` property and `N × 8` for a `double` one, in memory for every galaxy Mimic holds and in the output for every galaxy it writes: the four `sage26` histories add 16 bytes per snapshot per galaxy, which is 1,024 bytes on the Millennium packages, 800 on the Uchuu packages and 1,120 on Shin-Uchuu. To leave an array out of the output, set `output: false` on it in the model's `model_properties.yaml` (for `sage26`, on all four histories) and rebuild with `make MODEL=<name> SIMULATION=<name>` (which regenerates the code and schema); the memory is still used, because the arrays remain in the galaxy record. A model package that declares such a property has a galaxy record that depends on the simulation package as well as the model, so rebuild whenever `SIMULATION` changes. The two sections below say how each output format holds one.

### Reading HDF5 Output

```python
import h5py

with h5py.File("output/sage16-mini-millennium/model_000.hdf5", "r") as f:
    galaxies = f["Snap063/Galaxies"][:]
    metadata = f["RunProperties/FieldMetadata"][:]

    units = {
        row["field_name"].decode(): row["units"].decode()
        for row in metadata
    }

    mvir = galaxies["Mvir"]
    stellar_mass = galaxies["StellarMass"]

    print(f"Mvir unit: {units['Mvir']}")
    print(f"Loaded {len(galaxies)} objects")
```

A per-snapshot array property is one member of the `Galaxies` table, so h5py gives `galaxies["SFHMassDisk"]` as an `(ngal, N)` array, one row of N values per galaxy.

Per-file HDF5 output contains:

```text
/RunProperties/           # @UniqueGalaxyIDMultiplier (and @SeedAllSubhalos = 1 when on)
  Version/                # @version (git describe: the release tag, e.g. v1.2), @git_commit,
                          # @git_branch, @git_date, @build_date, @hdf5_format_version
  EnabledModules
  EventContracts          # present only when event contracts exist
  RateTransfers           # present only when a rate phase is configured
  Parameters
  Redshifts
  FieldMetadata           # field names, units, descriptions (once per file)
/Snap063/
  Galaxies
    @Ntrees
    @TotHalosPerSnap
  TreeHalosPerSnap
```

The master HDF5 file, `model.hdf5`, contains run metadata plus external links to the per-file outputs:

```text
/RunProperties/
  ...                     # the records above, RateIntegration and the run's settings (see below)
/Snap063/
  File000/Galaxies -> model_000.hdf5:/Snap063/Galaxies
  File000/TreeHalosPerSnap -> model_000.hdf5:/Snap063/TreeHalosPerSnap
```

A horizontal run's master links one partition file per requested output snapshot instead — each named for the snapshot it holds, not a chunk number — and no `TreeHalosPerSnap` link exists because horizontal-run output never carries per-tree structure. This is real output from an unsorted `output.snapshot_list: [5, 1, 0]`; every link still resolves to the partition file named for its own snapshot number:

```text
/RunProperties/
  ...                     # the records above, RateIntegration and the run's settings (see below)
/Snap000/
  File000/Galaxies -> model_000.hdf5:/Snap000/Galaxies
/Snap001/
  File001/Galaxies -> model_001.hdf5:/Snap001/Galaxies
/Snap005/
  File005/Galaxies -> model_005.hdf5:/Snap005/Galaxies
```

In every output file, the master and each per-file output, `RunProperties` records `Version`, `Redshifts`, `FieldMetadata` and the `UniqueGalaxyIDMultiplier` attribute, and, where there is something to record, `EnabledModules`, `Parameters` (the `modules.parameters` the run file set), `EventContracts` and `RateTransfers`; `SeedAllSubhalos` = 1 is added when `model.seed_all_subhalos` is on. So any one file tells you which pipeline and which `modules.parameters` values produced it. The run's other settings are attributes of the master file's `RunProperties` only, among them the substep rule (`SubSteps`, `TimestepScheme`, `MinDynamicSubsteps` and `MaxDynamicSubsteps`; a file written by an earlier build lacks `MinDynamicSubsteps`), the input it read (`SimulationDir`, `TreeName`, `TreeType`, `FirstFile`, `LastFile`), the cosmology, box size and particle mass, and `TargetFileSize` and `ForestsPerFile`. The rate phase's `RateIntegration` group, below, is also in the master only.

These run-file keys are not recorded in any `RunProperties`: `output.output_directory`, `output.output_format`, `input.processing_order` (`TreeType` implies it), `input.max_tree_depth`, `input.forest_distribution_scheme`, `input.exponent_forest_dist_scheme`, `input.retention_memory_ceiling_mb` and `input.forest_chunks`. Of `output.snapshot_list` the master records only the count, `NumOutputs`, although its `Snap<NNN>` groups show which snapshots were selected. The `metadata/` folder of the output directory holds copies of the run file and the simulation's configuration, so keep it with the output.

**Rate phase records.** When the run file configures a rate phase (a phase of `process_rates` modules, integrated under `modules.rate_integration`), and only then, two more records are written; a run without one carries neither, and `hdf5_format_version` is the same either way.

- `RunProperties/RateTransfers`, in the master file and every per-file output: one row per transfer of every module configured in the rate phase, in global transfer order (module name, then the order the module declares its transfers). Its fields are `module`, `transfer`, `from` and `to` (a property name, or `external`), `from_record` and `to_record` (the record each end is on: `self`, the galaxy whose law was evaluated, or `central`, its FoF central; `self` for an `external` end), `kind` (`internal`, `sink`, `source` or `slaved_source`) and `master` (a slaved source's master as `<module>.<transfer>`, empty otherwise).
- `RunProperties/RateIntegration`, in the master file only: a group whose attributes record the settings the run used — `scheme`, `relative_tolerance`, `absolute_tolerance`, `max_steps_per_segment`, `max_rejections_per_step`, `check_purity` (`true` or `false`) and `method` (one sentence naming the scheme's method and its fixed controller constants) — and whose datasets hold the run's step statistics, merged over every MPI task:

| Dataset | Contents |
|---|---|
| `StepTotals` | One row: `segments` (each component of a FoF group integrated across one substep), `accepted_steps`, `rejected_steps` and `law_evaluations` (each one call of every rate module's law per row of the component) |
| `StepMaxima` | One row: the most accepted steps, rejected steps and law evaluations in any one segment, and the largest `k_max` (over the entries holding content, the largest of an entry's segment length times the sum of its outflow coefficients, at any state where the laws were evaluated) |
| `KMaxHistogram` | Segments by their largest `k_max`, one bin per octave `[2^k, 2^(k+1))` for `k` from the attribute `octave_min_exponent` to `octave_max_exponent`, after a bin for zero and one for values below the lowest octave, and before a last bin for values above the highest |
| `AcceptedStepsHistogram` | Segments by their number of accepted steps `n`, binned by bit length: bin 0 holds `n = 0`, bin `b` holds `2^(b-1) <= n < 2^b` |
| `DeclaredDiscreteChanges` | Per conserved total (`total`, `count`): the discrete-phase dispatch units that changed the total beyond rounding under a `changes_totals` declaration |

Every statistic is an integer count or an exact maximum, so the values are the same whatever the MPI task count, the chunking or the driver; each histogram's counts sum to `StepTotals.segments`. The run also logs one `Rate integration:` line summarising them at the end, which is all a binary-output run records.

```python
with h5py.File("output/<run>/model.hdf5", "r") as f:
    rate = f["RunProperties/RateIntegration"]
    print(rate.attrs["scheme"][0].decode(), rate["StepTotals"][0]["segments"])
    for row in f["RunProperties/RateTransfers"][:]:
        print(row["module"].decode(), row["transfer"].decode(), row["kind"].decode())
```

### Reading Binary Output

Binary output has a small integer header followed by fixed-layout galaxy records. Use the run-local schema in `metadata/output_schema.json` — not the current checkout's model metadata, which may have changed since the run — to construct the dtype. The `output_schema` helper module ships with the plotting tool:

```python
from pathlib import Path
import sys

import json
import numpy as np

repo = Path("/path/to/mimic")
sys.path.insert(0, str(repo / "plot" / "mimic-plot"))

from output_schema import descriptions_from_schema, dtype_from_schema, units_from_schema

path = repo / "output" / "sage16-mini-millennium" / "model_z0.000_0"
schema = json.loads((path.parent / "metadata" / "output_schema.json").read_text())
dtype = dtype_from_schema(schema, binary=True)
units = units_from_schema(schema)
descriptions = descriptions_from_schema(schema)  # {field: human-readable description}

with path.open("rb") as f:
    ntrees = np.fromfile(f, dtype=np.int32, count=1)[0]
    ngalaxies = np.fromfile(f, dtype=np.int32, count=1)[0]
    halos_per_tree = np.fromfile(f, dtype=np.int32, count=ntrees)
    galaxies = np.fromfile(f, dtype=dtype, count=ngalaxies)

print(f"Read {len(galaxies)} objects")
print(f"Mvir unit: {units['Mvir']}")
```

A per-snapshot array property occupies N contiguous values of the record, and `metadata/output_schema.json` gives it `shape: [N]`; `dtype_from_schema` builds it as a sub-array field, so `galaxies["SFHMassDisk"]` is an `(ngal, N)` array, as in HDF5.

---

## Plotting

The plotting tool generates the standard diagnostic figures for a run directly from its run file. Activate the virtual environment first:

```bash
source mimic_venv/bin/activate

# All plots for the run
python plot/mimic-plot/mimic-plot.py --param-file=models/sage16/input/sage16_mini-millennium.yaml

# Specific plots
python plot/mimic-plot/mimic-plot.py --param-file=models/sage16/input/sage16_mini-millennium.yaml \
    --plots=halo_mass_function,stellar_mass_function

# Everything except the named plots (names must be registered by the model; unknown names are an error)
python plot/mimic-plot/mimic-plot.py --param-file=models/sage16/input/sage16_mini-millennium.yaml \
    --exclude=baryon_fraction

# Single-snapshot plots only, or evolution-across-redshift plots only
python plot/mimic-plot/mimic-plot.py --param-file=models/sage16/input/sage16_mini-millennium.yaml \
    --snapshot-plots
python plot/mimic-plot/mimic-plot.py --param-file=models/sage16/input/sage16_mini-millennium.yaml \
    --evolution-plots

deactivate
```

Plots are written under the configured output directory, normally `output/sage16-mini-millennium/plots/` for the shipped example.

The plotter takes the box size, cosmology, `input.simulation_dir` and `input.snapshot_list_file` as the run did: from the simulation package, overridden by the run file. It reads `simulation.box_size` in `Mpc/h` with h carried only and refuses anything else. A relative `output.output_directory` or input path is taken from the directory the plotter is run in when it exists there, otherwise from the repository root. A figure that raises an error is reported on stderr, even with `--quiet`, and listed as failed in the final summary; the other figures are still drawn and the exit status is 1. A binary output partition that is cut short or cannot be read ends the run with exit status 1.

The plot registry is model-specific — it lives in `models/<model>/plots/figures/` — and `mimic-plot` loads the one named by the run file's model. The `halos-only` registry intentionally advertises only halo/catalogue diagnostics. The `sage16rate` package uses `sage16`'s registry and figures, and the `sage26rate` package `sage26`'s, with five figures of its own in place of the same-named ones. The `hod` registry adds the mean occupation function with the analytic law overlaid (`hod_occupation`), the satellite radial and velocity profiles against their predictions (`hod_satellite_profile`) and the real-space correlation function (`hod_correlation_function`); the `sham` registry adds the stellar mass and black hole mass functions against their targets (a double Schechter function or a table; `black_hole_mass_function` is skipped unless the run matched black holes), the stellar-to-halo mass relation and satellite fraction, and a correlation function by stellar-mass threshold (`sham_correlation_function`). The sample-selected figures use `HODGhost == 0` or `ShamGhost == 0`, except the black hole mass function, which uses `BlackHoleMassStatus == 1`; the `sage26` registry keeps the `sage16` diagnostics and adds figures that correspond to figures of SAGE26's own plotting scripts and one figure of its own, the star-formation histories of its history arrays, 31 snapshot and 18 evolution figures in all. The `sham` registry has no evolution figures, so the plain plotting command skips that stage for SHAM runs. The detailed plotting manual is [plot/mimic-plot/README.md](../plot/mimic-plot/README.md): command-line options, available plot names, skipped-plot diagnostics, plotting native SAGE output for comparison, and adding new plot types.

---

## Calibrating a Model Against Observations

One run answers one question: what does this model produce at these parameter values? Calibrating a model against observations needs many runs. The bench, `bench/mimic-bench/`, is an offline tool for that. A calibration spec declares the model, simulation and box of tree files, the parameters searched (their ranges from the model package's `parameter_ranges.yaml`), the statistics each run is reduced to and the observations each is compared with; the bench runs your built `./mimic` over a design, verifies each run from its own record, keeps the reduced runs in a run store, fits an emulator of the statistics, and from it gives each parameter's sensitivity, the region of parameter space consistent with the observations and its posterior, and a best point found and checked on the real model. It also answers what the consistent values imply for statistics that were not fitted (`predict`), compares two calibrations (`compare`), and on a new model first checks that the whole chain recovers a truth it was given (`plant run`).

Start with the bench manual's [A calibration, start to finish](../bench/mimic-bench/README.md#a-calibration-start-to-finish): it gives the order the commands run in, the line each prints when it worked, and what a negative answer means. [Reading the outputs, and what things cost](../bench/mimic-bench/README.md#reading-the-outputs-and-what-things-cost) says how to read a validation verdict, an unconverged posterior and the benchmark's verdict, how many Mimic runs each command launches, and how to size a design. Each command's purpose, limits and exceptions are under [Commands](../bench/mimic-bench/README.md#commands), and `<command> --help` lists its options. The stored files' fields and each command's refusals are in [REFERENCE.md](../bench/mimic-bench/REFERENCE.md).

Run every command from the repository root as `mimic_venv/bin/python3 bench/mimic-bench/mimic-bench.py <command> ...`. The commands that run Mimic (`run`, `adopt`, `benchmark`, `confirm`, `predict --confirm` and `plant run`) need `./mimic` built for the spec's model and simulation, with the simulation's tree files in place.

### Where results are kept

The store is the directory the spec's `store:` entry names; every bench command but `plant points` reads or writes it. The shipped specs name none (a null `store:`, under which every command but `plant points` refuses without a store named), so name your own: give `--store PATH` before the stage word (`mimic-bench.py --store PATH report ...`), or set `MIMIC_BENCH_STORE`. The flag wins over the variable and the variable over the spec's `store:`; an empty variable is ignored, and a relative path is taken from the working directory.

`report` records the SHA-256 of the spec file's bytes and refuses any input whose recorded spec SHA-256 differs from it. Editing the spec's `store:` line changes those bytes, so `report` then refuses the records made under the shipped spec. `--store` and the variable leave the spec file untouched, so the records made under them are still accepted. What each other command refuses is in [REFERENCE.md](../bench/mimic-bench/REFERENCE.md#refusals-by-command).

## Troubleshooting

### Build Issues

**HDF5 not found**: Install HDF5 development libraries or build without HDF5:

```bash
brew install hdf5      # macOS/Homebrew
make USE-HDF5=no       # or skip HDF5 entirely (binary output only)
```

**Generated code is stale**: Regenerate after editing property YAML, module metadata, or module files:

```bash
make generate
make clean && make
```

**Unexpected build configuration**: Use `make info` to inspect the detected compiler, HDF5, MPI, model set, simulation package, and feature flags, and the Python environment against the pins in `requirements.txt`.

### Runtime Issues

**Non-zero exit code**: Treat the run as failed. Check the last error messages and rerun with debug logging:

```bash
./mimic --debug models/sage16/input/sage16_mini-millennium.yaml 2>&1 | tee debug.log
```

**Run file rejected at startup (model/simulation mismatch)**: The executable was built for a different `MODEL`/`SIMULATION` pair than the run file selects. Rebuild with matching selectors, e.g. `make MODEL=sham SIMULATION=micro-uchuu-ascii-horizontal` for the SHAM run file.

**Run file refused: "modules.parameters: '<Key>' is not read by any configured module"**: Every key under `modules.parameters` must be read by a module the run configures; the message names each one that is not, with its value: `modules.parameters: '<name>' is not read by any configured module (value '<value>'; misspelt, its module not configured, or read only beside another module)`. The usual causes are a misspelt key (compare it with the module's README), a key left over from a module removed from the phases, or a module missing from the phases. Fix the key or the pipeline and rerun. A `modules.parameters` value that is not a single value (a list or a mapping) is refused at startup too, naming the key.

**Run file refused: "key '<Key>' appears more than once"**: A key may appear once in each mapping of a run file or a simulation config. Mimic refuses a repeated key at startup, before it reads any value, naming the key, the mapping and the file: `parameter file '<file>': key '<key>' appears more than once in mapping '<mapping>' (Mimic would read the first and the Python tools the last)` (a key repeated at the top level says "at the top level" instead of naming a mapping; a simulation config's message begins `simulation config file`). The Python tools that read a run file (the plotting system, the bench and the test gates) keep the last of two equal keys where Mimic would read the first, so a repeat would mean one thing to the run and another to them. Delete the key you do not mean, for example the second `parameters:` block under `modules:`.

**Run refused: "Output snapshots <a> and <b> both have redshift <z> to three decimals"**: A binary output file is named by its snapshot's redshift to three decimals, so the second would overwrite the first. Drop one of the two from `output.snapshot_list`, or set `output.output_format: hdf5`, whose snapshot groups are named by snapshot number. `mimic-plot` finds a snapshot by the same rounded redshift, so it draws the first of the two; read the second from its group.

**Run refused: "Snapshot list '<path>' has <n> entries, more than the <N> elements of this build's per-snapshot galaxy properties"**: The build declares a per-snapshot array property (see Per-snapshot array properties under Units and Schema), and the run's scale-factor list, `input.snapshot_list_file`, has more entries than the simulation package's list that fixed N when the code was generated. The full message is `Snapshot list '<path>' has <n> entries, more than the <N> elements of this build's per-snapshot galaxy properties (MIMIC_SNAPSHOT_ARRAY_LENGTH, the entries of the compiled simulation's snapshot list); use a list of at most <N> entries or build for a simulation package whose list is as long`. Either the run file's `input.snapshot_list_file` points at a list longer than the build's simulation package supplies, or the build is for a different `SIMULATION` than the run file; rebuild with the `SIMULATION=` of the run file. `output.snapshot_list` is not the cause: it never changes this count.

**Run file refused: "unknown top-level key", "Unknown key" or "must be a mapping of keys and values"**: The first is a key Mimic does not know at the top level of the run file or simulation config (for example `Modules:` for `modules:`), the second one inside a section, and the third a section given a single value or a list. Compare the named key with a shipped run file; keys are case-sensitive and indentation decides which section a key belongs to.

**Cannot open input files**: Check `input.simulation_dir`, `input.tree_name`, `input.first_file`, `input.last_file`, and `input.snapshot_list_file`. Mimic creates output directories but does not create or download missing input data during a normal run.

**Missing mini-Millennium data**:

```bash
./scripts/first_run.sh
```

**Module-pipeline rejection at startup**: Mimic checks the module pipeline before any module is initialised, and the message names the phase or module. The snapshot-wide rejections are: `process_snapshot` placed in `pre_timestep`, `post_timestep` or a `phases:` entry (it belongs only under `modules.post_snapshot`); a FoF mode (`process_full_halo`, `process_per_event`, `process_by_galaxy`) listed under `post_snapshot` (use `process_snapshot`, which the module must advertise); a non-empty `post_snapshot` under a vertical reader (the vertical driver never holds a whole snapshot, so use a horizontal package or remove the phase; absent, `null` and `[]` are accepted); a non-empty `post_snapshot` in a horizontal run with `input.forest_chunks` above 1 (the message says a chunked sweep "never holds a whole snapshot's population at once, so the snapshot scope needs forest_chunks: 1"; set `forest_chunks: 1` or distribute over MPI ranks to reduce memory); a module listed more than once in `post_snapshot`, or an entry with more than one `name: mode` pair in any phase (each module needs its own `- name: mode` item, otherwise the extra pair would be silently dropped). The rate-phase rejections are: `process_rates` in `pre_timestep`, `post_timestep` or `post_snapshot`; a phase that mixes `process_rates` with another mode; a second rate phase; a module listed twice in the rate phase; a slaved source whose master module is not in the rate phase; a cycle among the conserved totals the rate modules couple; a transfer whose ends the generated reservoir table does not hold (rebuild with `make generate`); and a `modules.rate_integration` section with no rate phase, an unknown key or an out-of-range value. Each names the phase, module, key or totals. Separately, the `sham` modules check their own order in `init()`, after that pipeline validation and still before any snapshot is loaded. The run fails, with a message that starts `SHAM pipeline order:`, unless `pre_timestep` holds `sham_halo_history` once and then one survival module (`sham_retire_orphans`), and any matching module is listed once, in `post_snapshot`, the stellar one first when both are listed. It fails too without `model.seed_all_subhalos: true`, with an output snapshot above a Schechter target's `ShamTargetRedshiftMax` or `ShamBlackHoleTargetRedshiftMax`, or where a table target gives no mass function at the redshift asked of it.

**Rate-phase failure (`rate_failure_task<N>.txt`)**: The run ended with `Rate segment failed: cause <cause>...`, one line of the form `Rate segment failed: cause <cause>[, module '<m>', transfer '<t>'][, total '<total>'][, entry '<e>'], [a component of <N> row(s) from ]workspace row <w> (UniqueGalaxyID <id>), tau <tau>`, preceded by a few detail lines. The cause (`bad_coefficient`, `step_budget`, `rejection_budget`, `step_underflow`, `ledger` or `tracer_bound`) and `tau` are always present; each other field appears only where the cause has it. A law that returned non-zero is named by its module and return code. A `ledger` failure names no module, transfer or row: it names the conserved total and, in place of a galaxy, the component by its row count and first row. A `tracer_bound` failure names the tracer, its total and its first source when it has one. Read the file in the output directory: it holds the build's `mimic_version` and `git_commit`, the phase, snapshot, substep, `base_time` and `redshift`, the settings, the cause, each row's `dT` and segment length, the failing component's segment-start state and the coefficients of the failing evaluation as exact hexadecimal floats (`not_evaluated` for a coefficient whose law had not yet returned). A failed purity probe ends the run with a different line, `Rate law is impure: module '<m>', transfer '<t>', workspace row <w> (UniqueGalaxyID <id>), tau <tau>: <reason>`, and writes the same file with the cause `impure_law`. The file is written only on a failure, so an old file from an earlier failed run may sit beside new output; its `mimic_version`, `git_commit` and snapshot tell it from a fresh one. The cause tells where to look:

- `bad_coefficient`, `step_underflow` and `rejection_budget` usually mean a module's law returned a negative, non-finite or diverging coefficient. Rerun with `modules.rate_integration.check_purity: true` first, because a law that keeps state between calls or writes makes every other symptom unreliable. A sound law can also end in `rejection_budget` with the default `max_rejections_per_step`, where a flow leaves a reservoir that has only begun to fill, being new or just emptied: the flow out starts at zero and reaches the law's demand only once the reservoir holds enough, so the step must be very short. In such a case the failure file shows `tau` 0, and a `state` of 0 for the reservoir that the named transfer empties. Once `check_purity: true` has found nothing wrong with the laws, a larger `max_rejections_per_step` is the first change to try; if the run still stops, look for a fault in the law.
- `step_budget` means the system is stiff for the explicit scheme at the configured tolerances (raise `max_steps_per_segment` or loosen the tolerances only after confirming the law is right).
- `tracer_bound` means a tracer grew above its parent by more than rounding allows. The run stops even if the tracer would have fallen back below its parent later in the segment. `tau` is the start of the step that could not be taken; a `tau` of 1 with a step of 0 is instead the check at the segment's end, which fails when the excesses that each accepted step was allowed add up to too much. The usual reason is a source into the tracer (a yield) that does not vanish as the pristine part of its parent is exhausted: correct that law (the two schemes can differ in when such a law fails). If the law does vanish, its parent may be so nearly empty that the source is too fast for the steps tried, or a donor whose tracer is slightly above its parent, left so by a module or by earlier steps, may be feeding an empty or nearly empty reservoir; at `tau` 0 the start state in the failure file shows either. Where a module left the excess, correct the module. A larger `max_rejections_per_step` can help, but not into an empty reservoir that nothing else flows into. The [Rate Callback Contract](DEVELOPER-GUIDE.md#rate-callback-contract) gives the bound and how a step is held to it (*Tracer bound*).
- `ledger` means the segment's change in a conserved total did not match its external inflows and outflows to rounding, which points at a law whose declared transfers do not conserve.

**Rate scratch over the memory limit**: A message `Rate phase '<phase>' at snapshot <n>: a component of <N> row(s) of the FoF group whose central has UniqueGalaxyID <id> needs <b> bytes of rate scratch for <part>, more than the limit of <L> bytes per task, with scheme <scheme> and check_purity <true|false>` ends the run before the memory is requested. The limit is 4 GiB per task, fixed when Mimic is built. `<part>` is `its tables`, in which case the integrator's workspace would be needed on top of `<b>`, or `its tables and the integrator's workspace`. A group is never split, and neither more MPI tasks nor `input.forest_chunks` makes one group smaller. The message ends with the remedies that apply to the run: turning `modules.rate_integration.check_purity` off when it is on, the `explicit` scheme when the run is `implicit` and `<part>` includes the integrator's workspace (the tables do not depend on the scheme), and raising `RATE_SCRATCH_LIMIT_BYTES` in `src/include/constants.h` and rebuilding, which always applies. A raised limit covers the rate scratch only: each task needs that much memory on top of its other allocations, and more while the buffer grows, when the allocator may hold the old and the new block together. The [Rate Callback Contract](DEVELOPER-GUIDE.md#rate-callback-contract) gives what counts towards the limit and the measured bytes per row.

**Reservoir not valid when a rate segment starts**: A message `Rate phase '<phase>' at snapshot <n>, substep <i> of <m>: workspace row <w> (UniqueGalaxyID <id>, Type <t>) enters the rate segment with <Property> = <value>; a reservoir or tracer must be finite and not negative when a segment starts` ends the run before any law runs. The message names the phase, snapshot, substep, row, `UniqueGalaxyID`, `Type`, property and value, and does not name a module; it tells you to check the module that last wrote that property. The value was left before the segment by a discrete phase or by initialisation. Do not leave a negative rounding residue (for example from `x -= f * x`). Nothing is clamped.

**Undeclared change to a conserved total**: With a rate phase configured, a message `Undeclared change to conserved total '<total>' in phase '<phase>' by module '<module>'` (or by the phase's by-galaxy pass) means a dispatch unit changed a reservoir total without listing it in `changes_totals` in its `module_info.yaml`. A unit is a full-halo module's call together with the per-event consumers its events trigger, so the named module is the full-halo module of the unit: the change may have been made by a per-event consumer its events triggered. Declare the total in `changes_totals` of the module that changes it if the change is intended, or fix the module if it is not. A message `Conserved total '<total>' is not finite after <unit> in phase '<phase>'` is fatal whatever `changes_totals` declares: a discrete module left a reservoir infinite or not a number. A message `Conserved total '<total>' entered <unit> in phase '<phase>' not finite` means the total was already infinite or not a number when the phase began: the value was left by initialisation, by a phase that runs without the ledger or by a `post_snapshot` module.

**Record-creation refusals**: `module_create_record` returns an error (logged as `module_create_record refused for module '<name>': ...`) and the creating module fails the run. The reasons, each named in the message: it was called from `init()`, `cleanup()`, a `process_by_galaxy`, `process_per_event`, `process_snapshot` or `process_rates` callback, or outside any module callback (only a running `process_full_halo` callback may create; configure a creating module as `process_full_halo`); the `ModuleContext` was not the running callback's (`mismatched ModuleContext`); the row pointer was NULL; the host index is outside the committed rows; the host is itself a created record (`created rows cannot host`); the host is not Type 0 or 1, or has no galaxy; the host row has a `CentralHalo` other than its own index (`host row ... has CentralHalo ...; only the Type 0/1 row inheritance assembled for a subhalo slice (CentralHalo equal to its own row) can host`: a row a module promoted to Type 1 cannot host); or the host already has 1024 created records in this FoF step (the identity radix, a fixed number, not a physics cap). A module that creates in a substep phase creates once per substep unless it guards on `ctx->substep_number`. An event that names a row created in the same callback is rejected too: `module_emit_event invalid target_index=... outside the ... committed rows`; a later callback may name it.

**Created-record identity space does not fit (`does not fit int64`)**: At startup each driver logs one line, `Created-record identity space (<driver>, ...): units=..., rows_per_unit=..., radix=1024: fits int64` or `...does not fit int64; this run cannot create records`. A run whose modules create nothing is never affected, whatever the verdict. When the space does not fit, the first `module_create_record` call fails with `the <driver> driver's created-record identity space does not fit int64 (units=..., rows_per_unit=..., radix=1024)`. The measured budgets: the committed fixtures, mini-Millennium and full Millennium (vertical and horizontal) fit; the vertical driver on Shin-Uchuu ASCII and on full Uchuu does not, because the product of their forest count and per-forest identity range exceeds the budget (Shin-Uchuu's tree IDs already use about 61 bits). Those runs proceed as before but cannot run a record-creating module such as `hod_populate`; use the horizontal driver where a horizontal package exists (there is none for full Uchuu, so its horizontal budget is not evaluated). The developer guide records pair identity as the escape if a future dataset needs both.

**HOD and SHAM startup errors**: `hod_populate` must be configured exactly once in `modules.post_timestep` as `process_full_halo` (`... must be configured exactly once in modules.post_timestep ...`), nowhere in `pre_timestep` or a substep phase, and, when a `post_snapshot` phase is present, once there as `process_snapshot`; the vertical driver has no `post_snapshot`, so a run file without it is valid and runs without the audit. It also rejects non-finite or out-of-range parameters (`HODSigmaLogM` must be above 0, `HODAlpha` and `HODSeed` at least 0, `HODConcA` above 0). Separately, a host whose mean satellite count reaches the 1024 radix fails the run mid-run, at the first offending host in a `process()` call, not at startup (`has satellite mean lambda=...`; the same limit as the refusal above). The `sham` modules' order and redshift-window errors are in the module-pipeline entry above.

**Module not registered**: Run:

```bash
make validate-modules
make generate
make clean && make
```

This usually indicates a new module or metadata change was not regenerated, or a YAML configuration references the wrong module name.

### Plotting Issues

**Python import errors**: Activate the virtual environment:

```bash
source mimic_venv/bin/activate
```

**No plots generated or many skipped plots**: Some plots require populated galaxy-physics fields. A physics-free run can still produce halo-property plots, and the `halos-only` package avoids advertising galaxy-property plots in the first place. Run with `--verbose` to see skip reasons:

```bash
python plot/mimic-plot/mimic-plot.py --param-file=models/sage16/input/sage16_mini-millennium.yaml --verbose
```

**Virtual environment missing**:

```bash
python3.12 -m venv mimic_venv
source mimic_venv/bin/activate
pip install -r requirements.txt
```

---

## Documentation Directory

- [README.md](../README.md): project overview and shortest path to a first result
- [VISION.md](VISION.md): architectural principles and design boundaries
- [DEVELOPER-GUIDE.md](DEVELOPER-GUIDE.md): extending models, modules, simulations, properties, tests, and generated metadata
- [STYLE-GUIDE.md](STYLE-GUIDE.md): naming, comments, documentation, metadata, tests, and review conventions
- [plot/mimic-plot/README.md](../plot/mimic-plot/README.md): detailed plotting manual
- [convert/mimic-convert/HORIZONTAL-HDF5-FORMAT.md](../convert/mimic-convert/HORIZONTAL-HDF5-FORMAT.md): on-disk contract for horizontal HDF5 merger-tree input
- [convert/mimic-convert/README.md](../convert/mimic-convert/README.md): merger-tree converter manual
- [bench/mimic-bench/README.md](../bench/mimic-bench/README.md): bench manual (calibrating a model against observations)
- [tests/README.md](../tests/README.md): test-suite quick reference
- `models/<model>/README.md`: model-package science scope, module pipeline, parameters, plots, and references
- `simulations/<simulation>/README.md`: simulation-package data, units, snapshot lists, and maintenance notes

## Citations

Cite the references for the model package you used in your research — each package's README lists them. For the default `sage16` package, those are the SAGE papers:

- Croton et al. 2016, ApJS, 222, 22
- Croton et al. 2006, MNRAS, 365, 11
