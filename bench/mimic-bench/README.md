# Mimic Bench: Calibrating a Model Against Observations

**Purpose**: The manual for `bench/mimic-bench/`, the offline instrument that calibrates a Mimic model package against observations. A calibration spec declares what is run and what is varied; the bench fills a run store with verified Mimic runs reduced to the spec's statistics, fits an emulator of those statistics, and from it gives the parameters' sensitivities, the region of parameter space consistent with the observations and its posterior, and a best point found and checked on the real model. It sits beside `plot/mimic-plot/` and `convert/mimic-convert/` as Mimic's third standalone tool; most Mimic users never need it.

The bench consumes Mimic through its public interface only: a run file in, an HDF5 output and its metadata out, read with Mimic's own `plot/mimic-plot/hdf5_reader.py` and `plot/mimic-plot/output_schema.py`. Its code names no model, parameter, galaxy property or paper (a test enforces it): everything specific to a model lives in a calibration spec, a fit or check definition, the model package's `parameter_ranges.yaml` and the tables under `observations/`. For how the bench relates to the rest of the tree, see the [Developer Guide](../../docs/DEVELOPER-GUIDE.md#the-bench). What the bench is for and the principles it follows are in [VISION.md](VISION.md).

## Contents

1. [What it is for](#what-it-is-for)
2. [Setup](#setup)
3. [A calibration, step by step](#a-calibration-step-by-step)
4. [The calibration spec](#the-calibration-spec)
5. [Parameter ranges](#parameter-ranges)
6. [Statistics and targets](#statistics-and-targets)
7. [Fit and check definitions](#fit-and-check-definitions)
8. [The run store](#the-run-store)
9. [Commands](#commands)
10. [Extension files](#extension-files)
11. [What invalidates what](#what-invalidates-what)
12. [Controls and tests](#controls-and-tests)
13. [Limits](#limits)
14. [Module map](#module-map)
15. [Documentation Directory](#documentation-directory)

## What it is for

The bench gives three answers about one model package, one simulation box and a set of observations:

1. **Which parameters move which statistics.** `sensitivity` gives, for every statistic column the emulator supports, the first-order and total Sobol indices of each searched parameter, its main-effect curve and its direction, and names the inputs that move nothing.
2. **Which parameter values are consistent with the observations, and how tightly.** `region` gives the non-implausible region of a fit definition (its volume fraction, each parameter's range within it, where the shipped values sit), and with `--posterior` the posterior inside it: each parameter's intervals, whether it is constrained and whether it is degenerate with another.
3. **The best point on the real model, and whether it holds up.** `benchmark` searches the whole unit cube of the searched parameters with particle swarms started from the posterior's draws, whose every evaluation is a real, stored Mimic run, and labels the best run consistent or outside; `check` compares a run with held-back statistics no fit used; `confirm` re-runs the best point on another box of tree files.

`emulate` and its validation stand between the runs and the first two answers, `rescore` asks the third answer again under a second fit definition with no new run, and `report` writes the answers up, every number traced to the file it came from.

**It is not a general optimiser or a judge of a model's physics.** Every answer is relative to its spec, its fit definition and the runs in its store. The emulator-based answers (1 and 2) describe the emulator, which validation measures against held-out runs; only the benchmark, the check and the confirmation rest on real runs.

## Setup

**Python.** Python 3.12+ and the packages pinned in `requirements.txt` at the repository root; the bench uses `numpy`, `scipy`, `h5py`, `PyYAML`, `matplotlib`, `scikit-learn` and `threadpoolctl` (and `joblib`, scikit-learn's own dependency, which the bench does not pin). If you used `scripts/first_run.sh`, `mimic_venv` already holds them; otherwise, from the repository root:

```bash
python3 -m venv mimic_venv
source mimic_venv/bin/activate
pip install -r requirements.txt
```

Run every command from the repository root as `mimic_venv/bin/python bench/mimic-bench/mimic-bench.py <command> ...`. The bench's Mimic root is the repository the tool lives in, found from the package's own path; it is never the working directory, and there is no option to point it elsewhere.

**A built executable.** `run`, `benchmark` and `confirm` run `./mimic -q <run file>` from the repository root, so they need `./mimic` built for the spec's model and simulation, with the simulation's tree files in place:

```bash
make MODEL=sage16 SIMULATION=millennium                 # specs/sage16-calibration.yaml
make MODEL=sage26 SIMULATION=mini-millennium            # specs/sage26-calibration.yaml
make MODEL=sham SIMULATION=micro-uchuu-horizontal       # specs/sham-calibration.yaml
```

The template's output format must be HDF5. A run of an executable built for another model or simulation fails verification (Mimic records its `ModelName` and `SimulationName`). Every run key carries the store's executable SHA-256 (the origin of its lineage, see [The run store](#the-run-store)), so a rebuilt `./mimic` is refused by a store until `adopt` has shown that it reproduces the store's runs; once adopted, it reuses them. A store run by a binary its lineage does not list is never mixed with it, and the training data refuses rows whose runs carry more than one executable or inputs hash. `emulate`, `sensitivity`, `region`, `check` and `report` start no Mimic run. `rescore` starts none either, but hashes `./mimic` and the tree files to judge which stored runs are compatible, so it needs them present.

**The workspace.** A spec's `store` names the directory where everything the commands write lives (absolute, or relative to the spec file). The shipped specs name stores on the maintainer's machine; name your own with the top-level `--store PATH` (before the stage word: `mimic-bench.py --store PATH run ...`) or the environment variable `MIMIC_BENCH_STORE`, on a disk with room for the runs, the emulators and the analyses. The flag wins over the variable and the variable over the spec's `store`; an empty variable is ignored, an empty `--store` exits 2, and a relative override is taken from the working directory. The spec file is not edited, so its bytes, which `report` records, stay the shipped ones. The bench writes nothing in the checkout.

## A calibration, step by step

With the shipped `sage16` spec, its fit definition and its check definition, from the repository root (`B` abbreviates the entry point):

```bash
B="mimic_venv/bin/python bench/mimic-bench/mimic-bench.py"
SPEC=bench/mimic-bench/specs/sage16-calibration.yaml
FIT=bench/mimic-bench/specs/sage16-fit-core.yaml
CHECK=bench/mimic-bench/specs/sage16-check-heldback.yaml

# 1. Fill the store: the spec's design set and its validation set (1280 and 256 runs).
$B run --spec $SPEC --set design
$B run --spec $SPEC --set validation

# 2. Fit the emulator on the design set and validate it on the held-out set; note the id printed.
$B emulate --spec $SPEC --train design --validate validation --fit $FIT

# 3. Answer 1: sensitivity.
$B sensitivity --spec $SPEC --emulator <id>

# 4. Answer 2: the region and its posterior, proposing the next wave of runs inside it.
$B region --spec $SPEC --fit $FIT --emulator <id> --posterior \
    --propose-wave wave1 --runs 256 --holdout 64

# 5. Optionally refine: run the wave, refit on design + wave1, validate on wave1-holdout, and
#    compute the next region with a new --seed and --previous to see the volume change.
$B run --spec $SPEC --set wave1
$B run --spec $SPEC --set wave1-holdout
$B emulate --spec $SPEC --train design,wave1 --validate wave1-holdout --fit $FIT

# 6. Answer 3: the benchmark on the real model, its held-back check and a confirmation.
$B benchmark --spec $SPEC --fit $FIT --emulator <id> --region <store>/regions/<dir>
$B check --spec $SPEC --check $CHECK --benchmark <store>/benchmarks/<dir>/benchmark.json
$B confirm --spec $SPEC --fit $FIT --benchmark <store>/benchmarks/<dir>/benchmark.json --box 0,511

# 7. The write-up.
$B report --spec $SPEC --fit $FIT --sensitivity <file> --region <dir> \
    --benchmark <benchmark.json> --check <check.json> --confirm <confirm-h.json> --out <new dir>
```

Each command prints where it wrote. The shipped fit and check definitions say in their headers that they are provisional starting points, not the record of a calibration; the `sage26` and `sham` specs say that no result from them is quoted.

## The calibration spec

A calibration spec is one YAML file declaring what one calibration holds fixed and what it varies. It is read by `mimic_bench.calibration_spec`, against the repository: the template, the package's `parameter_ranges.yaml`, `simulations/<simulation>/simulation_info.yaml` and the scale-factor list it names, the tables under `observations/` and any extension file. The loader is strict: an unknown, missing, repeated or non-scalar key is refused, and so is any value the format leaves room to misread. Every refusal is a `CalibrationSpecError` (exit 1) whose message starts with the spec file and names the dotted key at fault (for example `statistics[0].target.conversion.x.h_power`). Scalars follow the YAML 1.2 core schema: `063` is the integer 63, `1e-2` is a float, only `true` and `false` (in any of the cases `true`, `True`, `TRUE`) are booleans, and `yes`, `on` or a date stay strings.

Three specs are shipped under `specs/`:

| Spec | Model on simulation | Box | Searched | Statistics | Design sets |
|---|---|---|---|---|---|
| `sage16-calibration.yaml` | `sage16` on `millennium` | files 0-7 of 0-511 | 13 parameters; `SubSteps` in [10, 50], log | six (three held back), five observation tables | `design` 1280, `validation` 256 |
| `sage26-calibration.yaml` | `sage26` on `mini-millennium` | files 0-7, the whole box | 13 parameters; `SubSteps` held at 10 | the `sage16` spec's six | `design` 64, `validation` 32 |
| `sham-calibration.yaml` | `sham` on `micro-uchuu-horizontal` | files 0-3, the whole box | 5 parameters; `SubSteps` held at 1 | one, against an analytic target from an extension file | `design` 32, `validation` 16 |

The `sage26` spec is a second-package check and the `sham` spec a second-package and modularity check (a package with no galaxy physics, under the horizontal driver, against an analytic target); each says in its header that no result from it is quoted.

The top-level keys, all required but `substeps`, `switches` and `extensions`:

| Key | What it declares |
|---|---|
| `model`, `simulation` | The package names under `models/` and `simulations/`. The template's `model.name` and `simulation.name` must be these. |
| `template` | The run-file template, relative to the repository root (an absolute path is refused). Every value the bench does not set is written to each run file exactly as the template writes it. |
| `box` | `{first_file, last_file}`: the tree files run, within the simulation's file range (`simulation_info.yaml`'s `input.first_file` to `input.last_file`). The volume is `BoxSize^3 x n_files / total_files` in (Mpc/h)^3, with `BoxSize` in Mpc/h. When the runs' tree type is `horizontal_hdf5` (the template's `input` block merged over `simulation_info.yaml`'s, compared case-insensitively), whose reader reads every snapshot file whatever the file range, the box must be the whole file range. |
| `substeps` | Optional. `{fixed: N}` (N >= 1, a constant design column) or `{range: [low, high], scale: log}` (integers, 1 <= low < high; drawn in log10 and rounded to the nearest integer, a design coordinate the emulator sees as `u_SubSteps`, the integer's unit coordinate over `[low, high]`; under design mapping 2 the draw spans `[low - 0.5, high + 0.5]`, so the end integers get full cells, where mapping 1 gave them half cells: see *Design mappings*). Without it `SubSteps` is held at the template's value, which must be a positive integer written in ASCII digits, and the design has no SubSteps column. |
| `parameters` | `{from_metadata: true, overrides: [...]}`. The searched and held parameters are the package's [parameter ranges](#parameter-ranges); `from_metadata` must be `true`. Each override is `{name, range?, scale?}`, names a searched parameter and replaces its range, its scale or both (never neither), leaving the template's value inside the range. |
| `inert_control` | `{name, range: [low, high], scale}`: a design coordinate written to no run file, so any response the emulator finds to it measures the emulator, not the model. Its name must not be a template parameter. |
| `switches` | Optional. `{<modules.parameters key>: <the template's value>, ...}`: run-file parameters held fixed that the parameter ranges do not list (flags, choices, single-valued settings). Each value must equal the template's, and a switch may not also have a range. With `switches`, every template `modules.parameters` key must be a parameter-ranges entry or a switch; without it, every key the ranges do not list is held at the template's value. |
| `extensions` | Optional. Extension files, relative to the repository root, whose components the spec uses (see [Extension files](#extension-files)). |
| `statistics` | What each run is reduced to and what each is compared with: a list of `{name, kind, target?, held_back?, select?, <the kind's own keys>}` (see [Statistics and targets](#statistics-and-targets)). |
| `design` | `{seed, sets: [{name, size}, ...]}`: the integer seed (>= 0) and the design sets, each a name and a size (>= 1). |
| `store` | The run store's directory, absolute or relative to the spec file; `--store PATH` or `MIMIC_BENCH_STORE` replaces it, the flag first (a relative override is taken from the working directory). |

Nothing is held silently: `run` first prints every run-file key held at the template's value (`SubSteps` when it is held, then each `modules.parameters` key that is not searched, in template order) with its value and why it is held.

**A design set** is a scrambled Sobol sample (`scipy.stats.qmc.Sobol`, seeded from `design.seed` and the set's position in `sets`) over the searched parameters in metadata order, `log10 SubSteps` when SubSteps is a range, and the inert control; the first `size` points of the smallest power-of-two sample are kept. A unit coordinate maps to a parameter's range linearly in its scale (log10 of the value for `log`, the value for `linear`). The design's CSV columns are `row_id` (`<set>-NNNN`, counting from zero), `u_<name>` and `<name>` per searched parameter, `u_SubSteps_drawn`, `u_SubSteps` and `SubSteps` when SubSteps is a range (only `SubSteps` when it is fixed; none when it is held), `u_<inert>` and `<inert>`, and `keep`. A set's name must be one path component: an ASCII letter or digit, then at most 63 ASCII letters, digits, `.`, `_` or `-`.

## Parameter ranges

The searched parameters come from the model package, not the spec: `models/<model>/parameter_ranges.yaml` lists, for each run-file parameter the bench may vary, its range and scale and whether it is searched. `sage16`, `sage26` and `sham` ship one. The file is a mapping with one key, `parameters`, a list of entries each holding exactly these keys in this order:

```yaml
parameters:
  - name: SfrEfficiency                  # a key under the template's modules.parameters
    description: Star formation efficiency
    range: [0.01, 0.25]                  # two finite numbers, low < high
    scale: log                           # log (low > 0) or linear
    searched: true                       # false holds it at the template's value
    reason: why it is searched, or why it is held
```

Defaults are not repeated: each is the template's value, which must lie inside its closed range (held entries included) and be a number. The reader (`mimic_bench.metadata`) refuses a missing or extra key, keys out of order, a name the template does not carry, a repeated name, a bad range or scale, a non-boolean `searched`, and an empty `description` or `reason`; each refusal is a `MetadataError` (exit 1) naming the file, the entry and the key. The `report` command prints each searched parameter's description and reason from this file.

## Statistics and targets

Each entry of `statistics` names a `kind` (a registered statistic kind), its own keys, and optionally a `target`, `held_back` and `select`. The loader reads the common keys `name` (unique), `kind`, `target`, `held_back` (`true` or `false`, false by default) and `select` (below) and hands every other key to the kind. A held-back statistic is reduced, emulated and analysed like any other but no fit definition may use it, so it stays an independent check. A statistic without a target is reduced, with its bin edges declared in model coordinates, but is compared with nothing.

**The built-in statistic kinds** (`mimic_bench/statistic_kinds.py`), all their keys required:

| Kind | Keys | Columns and values |
|---|---|---|
| `mass_function` | `property` (a mass), `snapshots` (exactly one), `bins: {edges}` in log10 of the declared coordinate | One per bin: log10 phi, phi in comoving h-free Mpc^-3 dex^-1 over galaxies of positive mass. |
| `binned_median` | `x_property`, `y_property`, `snapshots` (exactly one), `bins: {edges}` in log10 of x, `min_count` (>= 1) | One per bin: the median of log10 y over galaxies with both properties positive (NaN below `min_count`). |
| `density` | `property`, `snapshots` (one or more) | One per snapshot: log10 of the sum of every galaxy's value over the comoving h-free volume. |

Every galaxy of a snapshot is read, central, satellite and orphan alike, unless the statistic declares a `select`. Properties arrive in h-free units: Mimic's four mass labels (`Msun`, `Msun/h`, `1e10 Msun`, `1e10 Msun/h`) are converted to Msun through its `mass_to_msun` at the run's own `Hubble_h`, and `Msun/yr` is taken as it is; a property with any other unit label is refused unless its kind lists the label as one it converts itself. The volume is the spec's (Mpc/h)^3 volume divided by `hubble_h` cubed. Bins are `[lo, hi)`, the last closed.

**Selections.** `select` reduces a statistic over a subset of galaxies, with no extension file: a non-empty list of clauses, all of which a galaxy must satisfy. A clause is one of:

- `{property: P, in: [v, ...]}`: P equals one of the values (a non-empty list of distinct finite numbers), for example `{property: Type, in: [0]}` for centrals only;
- `{property: P, above: x}` or `{property: P, below: x}`: P is strictly above or below the finite number `x`;
- `{ratio: [P, Q], above: x}` or `{ratio: [P, Q], below: x}`: P over Q (two distinct properties) is strictly above or below `x`; a galaxy whose Q is not positive, or whose P or Q is not finite, fails the clause.

A clause takes exactly one of `property` and `ratio` and exactly one of `in`, `above` and `below`; anything else is refused, naming `statistics[i].select[j].<key>`. A comparison with NaN fails. Each selection property is converted as any property is (a mass label to Msun, `Msun/yr` as it is) and may also be labelled `dimensionless` or `none` (taken as written, as `Type` is); any other label is refused when the run is reduced, naming the property and the label. A threshold is therefore in those units: one on a ratio of two masses is dimensionless, and one on a specific star formation rate (`{ratio: [StarFormationRate, StellarMass], below: 1.0e-11}`, a quiescent selection) is in 1/yr. The selection is applied before the kind sees any array, so the kind's counts (and its `n_galaxies`) are of the selected galaxies, while the volume stays the simulated box's: a selected mass function is the selected counts over the whole box volume. A statistic without `select` reduces every galaxy, exactly as before. Numbers are kept as floats and `in` values sorted, so a reordered `in` list is the same selection; the clauses keep their order, which is part of the reducer-set identity, so reordering them changes it. An integer property holding a value beyond 2^53 in magnitude (a 64-bit galaxy ID, say) is refused as a selection property, since float64 cannot compare it exactly.

**The built-in target kinds** (`mimic_bench/target_kinds.py`):

- **`table`** (the default: a `target` without `kind` is a table) reads `observations/<table>.csv` and its YAML sidecar through `observations/mimic_observations.py`. It names the table's columns by role: `x` (the bin coordinate, for binned statistics) and `y`; `err`, or `err_low` and `err_high` together; optionally `label_column` and `label` to select one sample of a table holding several; `comparison_window: [z_low, z_high]`, which must hold every snapshot's redshift; for a `density` statistic, `matches: [{snapshot, rows, window?}, ...]`, the table rows matched to each snapshot (each row's `[z_min, z_max]` must hold the snapshot's redshift unless the match gives its own `window`); and `columns: {<column>: <conversion>}` for further columns an error model reads. For a binned statistic whose table holds one row per bin, the declared edges must be the midpoints of the table's adjacent bin centres, the outer edges mirrored, each bin holding exactly one centre.
- **`analytic`** (`{kind: analytic, function, params, label, note}`, all required) compares a statistic with a target function an extension file registers. The function is called as `function(centres, snapshots, redshifts, **params)` with the statistic's model-space column centres (None for snapshot columns), its snapshots and their redshifts, and returns one value per column in the statistic's output space; `params` maps each keyword parameter (an identifier other than `centres`, `snapshots` and `redshifts`) to a finite number, a string or a boolean. A statistic with an analytic target declares its edges in model coordinates. `specs/sham-calibration.yaml` uses `double_schechter`, registered by `specs/extensions/double_schechter.py`.
- **`model_run`** (`{kind: model_run, run, store?}`) compares a statistic with a stored run's own values: `run` is a run key (64 lowercase hex characters) and `store`, optional, the absolute directory of the run store holding it (the spec's own store when absent). Parsing reads no store, so a spec loads without one; the values are read when a fit definition is loaded, as the run's training values (each column's `y` in the statistic's output space, not floored) under the spec's reducer-set identity, and a run that is not stored, whose latest attempt did not pass Mimic's checks (a run that failed only by a reduction is accepted) or that has no reduction under that identity is refused. A column the run has no value for has none, and a masked such column is refused. The fit's identity follows the run's values, its key, the reducer-set identity and the error model, never the store's path. Its edges are declared in model coordinates and it provides no table data, so only an error model requiring no table data (the built-in `assumed` and `column_sigmas`) serves it.

**Conversions and witnesses.** A table target's `conversion` gives one entry per role it names and no other. An entry is `{function, h_power, table_h?, imf_shift_dex?, note?}` with `function` one of `convert_log_mass`, `convert_density` or `convert_log_density`, or `{function: none, note, scale}` with `scale` `linear` or `log10` (the coordinate role `x` takes no `scale`). `convert_density` is linear; the two log functions shift a log10 value, so an error column (`err`, `err_low`, `err_high` or a `columns` entry), being a difference of values, may not take one. `table_h` is required when the sidecar states none, `convert_density` takes no IMF shift, and a conversion whose `h_power` differs from the column's numeric sidecar `h_power` (or `none` on a column whose sidecar `h_power` is a non-zero number) is refused. Every converted column carries one witness, `{row, column, expected}`: a table cell whose converted value the loader recomputes at the simulation's `hubble_h` and refuses unless it agrees. The declared bin edges reach model coordinates through the `x` conversion. See `specs/sage16-calibration.yaml` for each form.

## Fit and check definitions

A **fit definition** (`mimic_bench.fit_definition`) says, for one spec, which statistics a calibration fits, which of their columns, how each column's observational error is made and how much each statistic counts. It is a YAML mapping with three required keys and two optional ones:

```yaml
name: <a name>
statistics:
  - name: <a spec statistic with a target, not held back>
    weight: <a number > 0>
    sigma_disc: <a number >= 0, in the statistic's output space>
    error_model: {kind: <a registered error model>, <its keys>}
    mask: {columns: [<label>, ...]} | {centres: [<centre>, ...]} | {snapshots: [<snap>, ...]}
    sense: upper | lower            # optional; absent for a two-sided target
implausibility_cut: <a number > 0>
validation:                       # optional; every key required when it is present
  coverage_min: <a number in (0, 1]>
  false_exclusion_max: <a number in [0, 1]>
  sharpness_max: <a number > 0>
  min_runs: <an integer >= 1>
wave_stop_change: <a number > 0>  # optional
```

`validation` is the criterion an emulator's validation on held-out runs must meet: the smallest coverage of each fitted group, the largest joint false exclusion, the largest sharpness of each masked column and the fewest distinct held-out runs (`emulate --validate` judges it). No value is built in. `wave_stop_change` is the region's wave stopping rule: the relative change of the non-implausible fraction below which another wave is not needed. Each enters the identity only when declared, so a definition without them keeps the identity it had; a shipped fit definition declares neither.

`mask` names the columns used: by label (a bin's `"[lo, hi)"` of its declared edges, a snapshot's `"snapNNN"`), by declared bin centre (bins only; each must match exactly one bin) or by snapshot (snapshot columns only). Every named column must exist, none twice, and each masked column's target value and sigma must be finite. The loader refuses an error model the statistic's target cannot serve, deciding from the components' declared capabilities and scales, never their names. Its identity hashes the loaded definition, every masked column's observed value, sigma and provenance, the SHA-256 of each table and sidecar read, and the fit code: `fit_definition.py`, `target_kinds.py`, `error_models.py` and `component_contracts.py` by their frozen digests and the fit code version (`mimic_bench/code_versions.py`), and each extension file that registered a target kind, target function or error model it uses, hashed as the spec was loaded. Refusals are `FitDefinitionError` (exit 1), naming the file and dotted key. Shipped: `specs/sage16-fit-core.yaml`, `specs/sage26-fit-core.yaml`, `specs/sham-fit.yaml`, `specs/sage16-fit-smf.yaml` (the `sage16` SMF-only definition, for `rescore`).

`sense` makes a statistic's target a limit: `upper` says the model must not exceed the target, `lower` that it must not fall below it, and any other value (`two_sided` included) is refused, naming `statistics[i].sense`. A limit counts only on its wrong side: every residual is taken from `sided(y - z)` (`mimic_bench.fit_definition.sided`), which is `max(y - z, 0)` for `upper`, `min(y - z, 0)` for `lower` and `y - z` without a sense, so the standardised residual `sided(y - z) / sqrt(sigma_obs^2 + sigma_disc^2 + V)`, the weighted chi-squared, the consistency and region implausibility `I`, the posterior's chi-squared term and a check's points are 0 on the satisfied side and at the target, and as without a sense on the wrong side. A column without a model value stays without one (never satisfied). This is a one-sided residual, not a censored likelihood: the posterior keeps the normalisation term `ln S` (the log of the predictive variance) on both sides, so at fixed variance its likelihood is continuous at the limit. The emulator's validation stays two-sided, since it measures the emulator at a run's own point whatever the target's sense. `sense` enters the identity only when declared, so a definition without it keeps its identity and every number it gave; A score's, `benchmark.json`'s and `check.json`'s rule gain a sentence on limits, and their columns (a check's points) carry `sense`, as do `region.json`'s usable columns; `posterior.json` records under `settings` the senses of the statistics whose usable columns entered the likelihood, and its likelihood statement gains the same sentence; `report` names each limit (a held-back point with its table rows) and whether it is satisfied.

A **check definition** (`load_check_definition`) has the same format for held-back statistics only, with no `weight` and no `implausibility_cut` (each refused by name) and no `validation` or `wave_stop_change` (unknown keys there), and a statistic that is not held back is refused. A check statistic may declare `sense` as a fit statistic does. It is never an objective: nothing that scores or searches accepts one, and a fit definition given where a check definition is needed (or the reverse) is refused. When the statistic's target kind can give one value per matched table row (the `table` kind can), each matched row is its own point, never combined with another. Shipped: `specs/sage16-check-heldback.yaml`.

**The built-in error models** (`mimic_bench/error_models.py`), their keys all required:

| Error model | Keys | Sigma per column |
|---|---|---|
| `table_linear` | `column` | A linear table error, converted as its column declares; to a log10 output space `sigma / (value ln 10)`. |
| `table_log` | `column` | A log10 table error, as the table gives it. |
| `table_log_asymmetric` | `low`, `high` | The larger of two log10 error magnitudes (a negative cell refused). |
| `table_sum` | `columns` | The plain sum of log10 error components the table states are summable (a negative cell refused). |
| `bootstrap_median` | `n_boot`, `seed` | For a table of objects: the standard deviation of `n_boot` bootstrap medians of each bin, NaN in a bin below `min_count`. |
| `assumed` | `sigma`, `label` | A declared sigma in the output space, the same for every column, labelled assumed in every report; one of the two built-in models an analytic or model-run target can use. |
| `column_sigmas` | `sigmas`, `label` | One declared sigma per column: `sigmas` is a non-empty mapping of column label to a finite number of at least zero, in the output space, and a column with no entry has a NaN sigma, which a fit definition refuses for a masked column; an entry whose label is no column of the statistic is refused when the definition is loaded. The other model an analytic or model-run target can use. |

A table model's columns must be ones the target declares through an error role or its `columns:`; the statistic's own `x` and `y` columns are refused as error columns (`bootstrap_median` reads them as its objects).

## The run store

The run store (`mimic_bench.store`) holds one verified, reduced Mimic run per physical run key, reused by every command that needs it.

**The run key** is the SHA-256 of a canonical JSON of the model, simulation, first and last tree file, `SubSteps`, the run file's parameter vector (every `modules.parameters` value as the run file writes it, a searched one as `repr` of its float), the SHA-256 of the whole run file with its output directory set to a placeholder (so the module pipeline, the snapshot list and every other key are covered), the store's executable SHA-256 (its lineage's origin, below), and `inputs_sha256`. The inert control is not in it, so design rows that differ only there share one run. `inputs_sha256` hashes the SHA-256 of each tree file the runs read and of the scale-factor list: for `lhalo_binary`, files `first_file` to `last_file` of the box; for `horizontal_hdf5`, one `snapshot_NNN.h5` per scale factor (not the dataset's `forests.h5`, which the reader never opens). Any other tree type is refused before any run. Tree-file hashes are cached in `<store>/inputs-hash-cache.json` by resolved path, size and modification time, so a file replaced by one of the same size and modification time keeps its old hash.

**The run files.** Each run file is the template with only these written: the output directory, the tree-file range (the box), `SubSteps` (the design row's, or the template's when held), the snapshot list (the sorted union of the statistics' snapshots) and the searched parameters. The template's output file name is kept and its output format must be HDF5.

**Verification.** Mimic accepts a misspelled run-file key, so a run is trusted only from what it recorded: its exit status, the run-file MD5 in its completion marker (`metadata/version_info.json`) against the bytes written, `RunProperties` (`ModelName`, `SimulationName`, `FirstFile`, `LastFile`, `SubSteps` and the `Parameters` table, the template's names in order with the run file's values) and a group for every snapshot of the snapshot list. Its `Hubble_h` and `BoxSize` must agree with the spec's. Every run of one binary in the store must record the same git commit and version (two binaries of one lineage may record different ones). Before a command, after each run and after the command, the tree files, the executable, the template, `simulation_info.yaml`, the model package's data files, the scale-factor list and Mimic's two helper modules are checked; any change stops the command (exit 2).

**Run-time inputs.** A run also reads two kinds of file that its key does not hash: the simulation package's `simulations/<simulation>/simulation_info.yaml` (cosmology, box and input metadata) and the model package's data files (every file below `models/<model>/modules/` that is not hidden, not under `_tests` or `__pycache__`, not a `.c`, `.h`, `.md`, `.txt`, `.py` or `.yaml` file, not an editor or patch leftover (a name ending in `~`, or ending `.orig`, `.bak`, `.rej`, `.swp` or `.tmp`): for `sage16` and `sage26`, the `.cie` cooling-function tables; directory links are followed, a link whose target is missing is no data file (one whose target returns after the command hashed the files is read by a run without being recorded, a race the bench accepts), and a directory that cannot be listed, or a file in it that cannot be inspected for another reason, stops the command). Everything else a run reads is in the key (the compiled-in sources through the executable's hash, the run file, the tree files and the scale-factor list). Each new attempt records their SHA-256 in `record.json` under `run_inputs`, by role: `simulation_info`, hashed from its parsed content (every scalar kept as its text, a repeated key refused) without the two path-valued keys `input.simulation_dir` and `input.snapshot_list_file` (the files they name are hashed already, in the key), so an edit to a comment, the layout or one of those paths changes nothing; and `data:<path>` for each data file, hashed from its bytes. A key whose latest attempt records other run-time inputs than the current ones is refused when any of its attempts passed, and re-run under the usual status rules when none did (see Reuse); `emulate` and the other readers of training data count its run stale for its rows, `rescore` counts it incompatible (`other run-time inputs`) and records the current ones under `compatible_with.run_inputs`, `check` refuses a run recorded under other ones before writing anything, and `confirm` refuses a best run recorded under other ones, each naming the role. A benchmark reads the run-time inputs before it accepts the emulator and holds every round to them: a file edited after that, or between two rounds, stops it (exit 2) before the round runs anything under the new file, naming the role. A run whose latest attempt records none (every run stored before they were recorded) is reused exactly as before, and never stamped afterwards, since nothing shows that its inputs were the current ones. Mimic reads another simulation config when the run file sets `simulation.config`, but the bench reads and records only the package's own, so a template that sets `simulation.config` is refused before any run, naming the key.

**Reduction.** A verified run is reduced under the spec's **reducer set**: the statistics' model-side definitions (their kind, snapshots, model-space edges and volume) and the reduction code (see [What invalidates what](#what-invalidates-what)). Its identity names the reduction file, so one run may hold reductions under several reducer sets.

**Reuse.** For each key a command needs:

- a record whose latest attempt records `run_inputs` other than the current ones, and of which any attempt passed (`verified`, or `failed` only by a reduction), is a failed key, reported as `run-time inputs changed:` with each changed role and its recorded and current SHA-256 (shortened), also printed as one `error:` line for the command, naming the first refused key and how many others were refused (so a benchmark stops on it rather than scoring a failed run), and `run` exits 2. Such a key stops the whole command, looked for before any run starts (a design, its keep marks and a reused key's rows may still be written): no other key is run or reduced (each key that needs it is reported `not run`, naming the first refused key), while stored keys are still reported. The refused key is never re-run, reduced or rewritten, even with `--retry-failed`, because its reductions were made under the superseded inputs: restore the file, or run in a new store. A key whose attempts all failed, were `unverified` or were `interrupted` holds no reduction and is not refused: the rules below re-run it (a `failed` one with `--retry-failed`), and the new attempt records the current inputs. The rules below apply to every other record;
- a record whose latest attempt passed Mimic's checks and holds a reduction under the requested reducer set is reused, never re-run;
- a key whose latest attempt failed for this command (its run failed, or its reduction under this reducer set failed) is reported, skipped and counted, and `run` exits 2; `--retry-failed` re-runs it as a new attempt under the same key;
- a run whose raw output was kept is verified again and reduced from the kept output under a new reducer set, with no new run;
- a verified run without the requested reduction and with no kept output is re-run as a new attempt (`record.json` keeps every attempt);
- an `unverified` or `interrupted` latest attempt is re-run;
- a record whose attempts cannot be read is a failed key, reported as `malformed run record: <path>`, never re-run, even with `--retry-failed`, and left unchanged: archive the record by hand to run the key again;
- a `record.json` that exists but cannot be read (truncated, not JSON, not an object, another key's, a directory, a dangling link, or refused by the operating system: permission denied, a link loop, a link below a regular file) is a failed key, reported as `unreadable run record: <path>`, never re-run, even with `--retry-failed`, and left unchanged with the rest of the key's directory: archive the directory by hand to run the key again; only a key with no `record.json` is a partial run, cleared and run;
- a key with no record is run; leftovers of an interrupted run (an output directory, or a run directory with no `record.json`) are removed first, never trusted.

**Keep.** Raw output is deleted once a run is reduced unless a row of the command's set for that key is marked `keep`. `run --keep N` marks the set's first N rows (and only them) and rewrites the stored design's `keep` column; without `--keep` the stored marks stand (a new set's rows are all 0).

**Layout.**

```text
<store>/.lock                    held by one command at a time (host, PID, start time)
<store>/inputs-hash-cache.json   the tree files' SHA-256 by path, size and mtime
<store>/lineage.json             the binaries whose runs are the store's executable's (above)
<store>/adoptions/<trial>/       adopt's trial stores, one per invocation, never reused or deleted
<store>/manifest.sha256          every file under runs/ and designs/
<store>/designs/<set>.csv        a design set's rows (columns above)
<store>/designs/<set>.json       its provenance (seed, set index, size, scipy and numpy versions;
                                 for a proposed set, its kind, CSV SHA-256 and the caller's record)
<store>/runs/<key>/run.yaml      the run file of the latest attempt
<store>/runs/<key>/mimic.log     its stdout and stderr
<store>/runs/<key>/record.json   the key's fields, every attempt, the rows mapped to it, the
                                 reductions present
<store>/runs/<key>/reductions/<reducer-set id>.json   NaN written as null; its last key,
                                 environment, records the reducing process (the bench's commit
                                 and local changes, whether in the package or in the three hashed
                                 helpers outside it, library, BLAS/LAPACK and Python versions),
                                 so the manifests of the same runs reduced on two machines differ
<store>/output/<key>/            raw output while it is reduced; kept only when marked keep
<store>/emulators/<id>/          emulate, emulate --validate, sensitivity
<store>/regions/<dir>/           region (and region --posterior)
<store>/benchmarks/<dir>/        benchmark, confirm
<store>/checks/<dir>/            check
<store>/rescores/<fit id>/       rescore
```

**The manifest** (`manifest.sha256`) lists every file under `runs/` and `designs/` in the format `shasum -a 256 -c` reads from inside the store (`<sha256>  <relative path>` per line, sorted by path). It is updated once per storing step, when the step ends, however it ends (once per command for `run`, once per round for `benchmark`, and once for each proposed set or region wave stored on its own, so `confirm` updates it twice): the lines under each run key the step wrote and under `designs/` are recomputed, and every other line is kept as it was. A file or directory present that cannot be read (permission denied, a link loop, a link below a regular file, a dangling link) is left out of it, and the command prints `manifest: N files could not be read and are not listed`. It is not verified when a command starts: a key's directory edited or archived by hand keeps its old lines until a command writes under that key, and after a command that was killed or whose manifest write failed it lags the files. In either case remove `manifest.sha256` and the next command that writes to the store rebuilds it in full from every file under `runs/` and `designs/`, as it does for a manifest that is missing or malformed (a `region` command without `--propose-wave` writes nothing to the store). The analyses' directories are outside it; each of their files records the SHA-256 of the files it rests on. Verify the runs and designs by hand with:

```bash
cd <store> && shasum -a 256 -c manifest.sha256
```

**The lock.** A command holds `<store>/.lock`, created exclusively, and removes it when it ends, interrupted or not. An existing lock refuses the command (exit 1). A stale lock, left only by a crash or SIGKILL, is never removed by the bench: check that no command is running, then remove it by hand.

**Proposed sets.** Besides the spec's own Sobol sets, the store holds proposed sets: rows at points an analysis chose (a `region` wave, a `benchmark` generation, a `confirm` run), stored once and never overwritten. Every reader of a stored set rebuilds a spec set and compares it with its CSV, and checks a proposed set's CSV against its recorded SHA-256 and every row against the spec's current mapping from unit coordinates to values, bit for bit.

**The lineage.** `<store>/lineage.json` lists the binaries whose runs the store treats as one executable: `{"format_version": 1, "members": [...]}`, the first member the origin (`sha256`, `role: origin`, `utc`) and each later one a binary `adopt` admitted (`sha256`, `role: adopted`, `utc`, its `git_commit` and `version`, and `adoption`: the evidence set, rows and keys, the per-statistic counts and maxima, the reducer-set identity, the run-time inputs, and the bench's commit, libraries and platform). The origin's SHA-256 is the store's executable: every run key and record carries it, whichever member ran, and each new attempt records the binary that made it under `executable_sha256`. The first command that writes runs to a store without the file writes it, holding the store lock, before any design or run: the binary is the origin when the store holds no run, the one executable its records carry when that is the binary; a store whose records carry another executable is refused naming `adopt`, one whose records carry two is refused naming each with its run count, and one with a record that cannot be read is refused naming it (exit 2, nothing written). A binary the lineage does not list is refused by `run`, `benchmark`, `confirm` and `rescore` before they write anything, naming its first 12 digits, the origin's and `adopt` (exit 2); read-only commands on a store without the file behave as before. A benchmark or confirmation is also held to the binary it started with, so one switched mid-command stops it even when both binaries are members. The file is in no manifest and no hash; a malformed one (another `format_version`, no members, a first role other than `origin` or a later one other than `adopted`, a `sha256` that is not 64 lowercase hexadecimal digits or repeats) is refused naming the field.

**Design mappings.** How a unit coordinate becomes a value is versioned, and each design records its mapping: `designs/<set>.json` holds `mapping: 2`, and a file with no `mapping` (or a CSV stored without its JSON) is mapping 1. Mapping 1 maps a log-scale coordinate with the C library's `log10` and power, whose last bit can differ between platforms, and rounds a drawn SubSteps coordinate mapped over `[low, high]`, so the two end integers get half cells and are drawn about half as often as the others. Mapping 2 maps a log-scale coordinate in 40-digit decimal arithmetic, the same float on every platform for the same Sobol coordinates (from the same SciPy version), and maps a drawn SubSteps coordinate over `[low - 0.5, high + 0.5]`, so every integer, the ends included, gets a full cell; a linear coordinate maps the same under both. New sets take mapping 2 and write their JSON before their CSV; a stored design keeps its own mapping, is rebuilt under it, and keeps its run keys, and `confirm` rebuilds a benchmark's best point under its set's mapping. Sharing one store across platforms is still unshown.

## Commands

Every command takes `--spec <calibration spec>` and reports a refusal as `error: <message>` on stderr. **Exit status: 0 on success, 1 for a refused input (an input you can fix: an invalid spec, metadata, fit or check definition, a refused extension file, a locked store, and the refusals listed per command), 2 for any other error** (a usage mistake, which argparse reports; a failure the command reports; an unexpected exception, printed as `error: internal error:` with the traceback). `--help` lists the commands and `<command> --help` the options of one; the main exit cases of each command follow, and the code is the authority.

### run

```text
run --spec S --set NAME [--workers 8] [--timeout-s 900] [--keep N] [--retry-failed]
```

Makes every row of a design set (one of the spec's, or a stored proposed set) a verified run reduced under the spec's reducer set, running `./mimic` only for what the store lacks (see [The run store](#the-run-store)). `--workers`: runs at once; `--timeout-s`: seconds one run may take; `--keep N`: keep the raw output of the set's first N rows; `--retry-failed`: re-run each key whose latest attempt failed. It prints the held-fixed keys first and the counts at the end. SIGINT or SIGTERM stops it cleanly: no run starts, running Mimic process groups are terminated, and what is finished is recorded.

- **0**: every row has a verified run reduced under the spec's reducer set.
- **1**, before any run: a set name outside the pattern, an unknown set, a stored design that differs from the rebuilt one, a tree type whose files the bench cannot name (any but `lhalo_binary` and `horizontal_hdf5`, or a `horizontal_hdf5` `tree_name` other than `snapshot_%03d.h5`), a locked store.
- **2**: a failed run or reduction, a failed key skipped without `--retry-failed`, a malformed or unreadable run record, a stored run with a passed attempt recorded under other run-time inputs, a binary the store's lineage does not list or a store without a lineage whose origin cannot be inferred (both before any run, naming `adopt` where it applies), a changed input, a commit or version mismatch, an interruption, a `--workers`, `--timeout-s` or `--keep` out of range.

### adopt

```text
adopt --spec S [--workers 8] [--timeout-s 900]
```

Admits the `./mimic` on disk (the candidate, a rebuild) to the store's lineage once it reproduces stored runs exactly, so the store's run keys, records, regions, benchmarks and rescores stay valid across the rebuild. Holding the store lock for the whole command, it takes the evidence from the spec's first design set: of the rows whose stored run `run` would reuse under the current reducer set (a passed latest attempt and its reduction file), the lowest and highest on each axis (each searched parameter's `u_<name>` and, when SubSteps is a range, `u_SubSteps`) and the row nearest the centre, at most `2 d + 1` rows (29 for `sage16`). It rebuilds them as the proposed set `adopt-<12 digits>`, checks each run file equals the stored row's, and runs them in a fresh trial store, `<store>/adoptions/<12 digits>-<UTC time>/` (a numeric suffix when that exists), with its own lineage, manifest and a copy of the store's tree-file hash cache. Every invocation makes a new trial and re-runs its evidence (minutes); none is reused or deleted. The evidence round is held to the candidate hashed at the start, and each scratch run must record it. Each row's stored `run` block and `statistics` must equal the scratch ones as JSON text, value for value (bit for bit, NaN as null); the run block is compared apart from the statistics, whatever they are named. Whatever the outcome it prints, per statistic, the number of values compared (every number of its document, the spec's constants such as bin edges included), the number of finite values the runs produced (its column transform's values, which an emulator trains on; for a kind without a column transform, the finite numbers of its stored documents) and the largest absolute difference (`0.0` on a pass), before any refusal: these maxima are the measurement a tolerance would need, and none is applied. A statistic whose runs produced no finite value (a binned median with every bin below its minimum count, say) shows nothing and is refused, as is one whose column transform cannot read its stored reduction. Only then is `lineage.json` written, the candidate appended as `adopted` (on a store with no lineage, the origin its runs carry and the candidate in one write). A candidate already in the lineage, the origin included, is re-verified and nothing is recorded. SIGINT or SIGTERM is deferred to the command's next checkpoint, so it never leaves the lock behind: before `lineage.json` is written it stops the command (exit 2) with the lineage unchanged; once it is written, the adoption is committed and the command exits 0. A signal in the instant the command hands back its handlers may still print `interrupted`: the binary is adopted exactly when `lineage.json` lists it.

The evidence shows that the candidate reproduces what the spec's statistics retain at the rows re-run, on this platform, not that its whole output is the same: a change that moves no reduced value at those points goes unseen. Runs already keyed under another executable (a store's runs from before a lineage, of two executables) are not joined by it, and a changed tree file or scale-factor list is never adopted: those change the inputs' hash and are meant to give new runs.

- **0**: the candidate is adopted, or is already a member and reproduces the stored runs.
- **1**: a store with no run, a first design set none of whose rows is eligible (naming the set), a row's run made under other run-time inputs (naming the role), a rebuilt run file that differs from the stored row's (naming the key), an output that differs (naming the statistic or the run block, the field and the index, both values and the largest absolute and relative differences, and the libraries when the stored reduction's differ from this process's), a statistic whose runs produced no finite value or whose column transform cannot read its stored reduction, a locked store, or another refusal `run` makes before a run.
- **2**: an evidence run that failed or was interrupted, an interruption before `lineage.json` is written, the binary replaced during the command, a scratch run not made by the candidate, a record that cannot be read when the store has no lineage, a `--workers` or `--timeout-s` out of range. The trial directory stays; `lineage.json` is unchanged.

### emulate

```text
emulate --spec S --train SET[,SET] [--restarts 1] [--seed 0] [--workers 1] [--calibrate-set SET]
        [--min-finite-fraction 0.95] [--floor-empty] [--validate SET --fit F]
emulate --spec S --emulator ID --validate SET --fit F
```

The first form fits the multi-output emulator to the store's verified runs of the named sets, reduced under the spec's reducer set: one scikit-learn Gaussian process per supported column (a constant times an anisotropic Matern 5/2 kernel plus a fitted white-noise nugget, on the unit-cube inputs, each training run's own noise variance declared at its point), hyperparameters by maximum marginal likelihood with `--restarts` extra starts drawn with `--seed`, columns fitted over `--workers` processes. A column is supported when it is finite in at least `--min-finite-fraction` of the training rows (default 0.95, a number in (0, 1]) and not constant; the others are listed with their reasons. A value other than the default changes the training identity and is recorded in `emulator.json` under `training.options`; `region`, `rescore` and `benchmark` re-read the training sets with the recorded value, so an emulator fitted with one is accepted, and one fitted with the default (which records none) is unchanged. It saves `<store>/emulators/<id>/` (`emulator.json`, one `model-NNNN.joblib` per column, and `environment.json`, the fitting process's bench commit, library, BLAS/LAPACK and Python versions, unverified provenance outside the id that a load neither reads nor requires) and prints the id (the SHA-256 of `emulator.json`) and the supported and unsupported columns. The training data is read holding the store lock; the fit runs with it released, and the save waits for a lock another command took meanwhile.

**Floored empty bins and the count read-out.** By default an empty bin has no training value. With `--floor-empty`, empty bins are trained as count-floored upper bounds: each empty bin of a statistic whose column transform can floor it (the built-in mass function) and whose volume the reduction records trains on `log10(1 / (volume x width))`, its value with one object, with the variance of one object, `LOG10E^2` (0.18861). The value is an upper bound, not a measurement; every other statistic is read as without the option. The option changes the training identity and is recorded under `training.options` (beside `min_finite_fraction` when that is not the default too), with `training.count_floored` listing each column it floored and in how many rows; the command prints the rule and those columns. `region`, `rescore` and `benchmark` re-read the training sets with it, and validation reads held-out values unfloored, so it judges measured values only. Before fitting, the command also prints each column finite in fewer than all the training rows with its finite fraction before flooring and the minimum and median count of objects behind it over the rows (the mass function's bin counts, the binned median's bin counts; `no count recorded` for a column whose transform gives none, such as the density), so a small pilot set shows whether a design will contain the objects.

**Variance calibration.** After the fits, each column's latent and nugget variances are multiplied by one scale `lambda_k`, fitted on the calibration set: the last set named in `--train`, or the training set `--calibrate-set` names. For each of that set's runs the fitted model gives, in closed form, the residual and the latent-plus-nugget variance `s^2` it would have predicted with the run left out (rows that share a run, differing only in the inert coordinate, are left out together), and `lambda_k` solves `mean(e^2 / (lambda s^2 + V)) = 1`, `V` the run's own noise variance, which is never scaled. The scale may be below 1 (the fitted variance was too cautious) or above it; it is held within [1e-3, 1e3] and flagged `lower` or `upper` at a bound, and a column with fewer than 30 calibration runs with a value for the column (counted before any run is dropped for want of a usable variance) keeps 1 (`too_few_rows`). It is one number per column, applied over the whole input space although fitted on the calibration set's runs: when the newest set is a focused wave, the variance is calibrated for that region and may be too small far from it. The mean is unchanged, and every later use of the emulator's variance (validation, `sensitivity`, `region` and its posterior, `benchmark`) carries the scale. `emulator.json` records per column the fitted `nugget`, the `calibrated_nugget` (the scale times it, the one used) and the `calibration`: the scale, its flag, the set, the rows used and dropped and the uncalibrated ratio `f_at_1`. The command prints, per statistic, the median and range of the scales and the count of each flag. An emulator saved before the calibration (record format 2) is refused at load: refit it.

With `--validate SET --fit F`, or in the second form for a stored emulator, it validates the emulator on a held-out set (never one it was trained on) over the fit definition's masked columns: per statistic group, the coverage (the fraction of pairs with `|z| < 2`, `z` the residual over the predictive sd) with its 95% interval clustered by run (the pairs of one run are correlated; none below two runs); per masked column, the sharpness (the RMS predictive sd over the RMS residual, exactly 1 for an exact predictive variance), a group's sharpness being the largest of its columns'; the false exclusion joint over the masked columns (the fraction of held-out runs implausible against their own values) with its exact 95% interval (none when a run key repeats among the rows); the masked columns dropped with their reasons; and per-bin failures, widths and sharpness, each with its denominator.

When the fit definition declares a `validation` criterion (see [Fit and check definitions](#fit-and-check-definitions)), the validation is judged and the verdict printed as one line, `validation verdict: pass` or `fail`, naming each failed and each marginal clause. Each fitted group (each statistic with a masked column) has a `group` clause, which fails when none of its masked columns is usable or it has fewer than 200 pairs (a fitted group is never skipped); a usable group then has a `coverage` clause (at or above `coverage_min`) and a `sharpness` clause for each of its masked columns with at least 200 pairs (at or below `sharpness_max`; a column with fewer has its sharpness reported, not judged). Then come the joint `false_exclusion` clause (at or below `false_exclusion_max`) and a `runs` clause (distinct held-out runs at least `min_runs`). The point estimates are judged as declared; a passing clause is marginal when its interval crosses its threshold (the coverage's lower end below `coverage_min`, the false exclusion's upper end above `false_exclusion_max`), and a passing verdict is marginal when any clause is. With a criterion, an emulator that supports none of the masked columns, or a held-out set with no value in any of them, gives a failed verdict on the `group` clauses rather than a refusal. A fit with no criterion prints `validation verdict: not judged (the fit declares no validation criterion)`. Every verdict exits 0; `region`, `benchmark` and `rescore` read it (see their sections) and `sensitivity` lists it.

It writes `<store>/emulators/<id>/validation/<fit identity>/<set>.json` (format 2, the full fit-definition identity naming the directory) with the measures, the criterion under `thresholds` and the `verdict` (both null without a criterion), replacing an earlier validation of that set under the same fit definition. A validation under another fit definition writes its own record, and a `validation-<set>.json` written by an earlier version of the bench is neither read nor replaced.

- **0**: fitted and saved (and validated and written, with `--validate`, whatever the verdict).
- **1**: options outside the two forms (`--calibrate-set` with `--emulator` among them); an unknown set or one not stored; a `--calibrate-set` that is not one of the training sets (refused before any column is fitted); no usable run or no supported column; a statistic whose kind has no column transform; training runs made by more than one executable; a seed above 2^32 - 1; a store that does not exist; with `--validate`: a held-out set among the training sets or holding a training run, run by another executable, an unknown or altered emulator, one of another reducer set, a store that no longer shows the emulator's training runs, no masked column it supports with a held-out value (when the fit declares no criterion). A refused validation of a newly fitted emulator leaves it saved, and the message names its id.
- **2**: a usage mistake (a negative seed among them); an interruption while waiting for the lock (the emulator is not saved) or during the save (it is saved).

### sensitivity

```text
sensitivity --spec S --emulator ID [--substeps N] [--n 4096] [--draws 100] [--seed 0]
```

Per supported column of a stored emulator, over the searched box with SubSteps conditioned at one value (`--substeps`, by default the template's; refused for an emulator without a SubSteps input, whose fixed value is used): the first-order and total Sobol indices of the emulator mean (Saltelli design of base sample `--n`, a power of two), the main-effect curve of each input, its classification (moves it: total index >= 0.05; acts only together: total minus first-order >= 0.05 with first-order < 0.05; its range in output units; rising, falling, flat or non-monotonic), and each index's spread over `--draws` joint posterior draws of the latent function (no nugget) on a capped design of at most 2048 points. An input whose total index is below 0.01 in every supported column is inert. Writes `<store>/emulators/<id>/sensitivity-ss<SubSteps>-<settings hash>.json` and a Markdown table per statistic beside it (`.md`), and prints the inert inputs. It also prints one line per validation record of the emulator (the held-out set, the first 12 hex digits of the fit identity for a record under `validation/<fit identity>/`, and `pass`, `fail` or `not judged`; a legacy `validation-<set>.json` is `not judged`), never refuses on them and writes nothing for them.

- **0**: the analysis is written.
- **1**: an unknown or altered emulator, one of another reducer set or other inputs, `--substeps` outside the spec's range or given without a SubSteps input, no template `SubSteps`, `--n` not a power of two, a seed above 2^32 - 1, a store that does not exist, a locked store.
- **2**: a usage mistake (a negative seed, `--draws` below 2, `--n` or `--substeps` below 1).

### region

```text
region --spec S --fit F --emulator ID [--n 131072] [--seed 0] [--substeps N] [--inert 0.5]
       [--previous <region.json>] [--propose-wave NAME --runs N --holdout N]
       [--posterior [--walkers N] [--ess 1000] [--min-draws 200000] [--max-steps 300000]
                    [--posterior-seed 0] [--truth FILE]] [--allow-unvalidated]
```

Re-reads the emulator's training data (refused unless its identity is the recorded one) and evaluates, on a scrambled Sobol sample of `--n` points of the searched parameters (SubSteps conditioned as for `sensitivity`, the inert coordinate at `--inert`), the implausibility of every usable masked column:

```text
I_k = |E_k - z_k| / sqrt(var_emu_k + nugget_k + V_k + sigma_obs_k^2 + sigma_disc_k^2)
```

with the emulator's mean, latent variance and nugget, the target's value and sigma, the statistic's discrepancy sigma, and `V_k` the noise variance of the nearest training run in the searched coordinates (an approximation every output states). A point is non-implausible when its second-largest `I_k` is below the fit's `implausibility_cut` (its one `I` with one column). It writes `<store>/regions/<fit id>-<emulator id>-ss<SubSteps>-<settings hash>/region.json` and `region.npz` and prints the volume fraction with its 95% Clopper-Pearson interval, the declared, emulated and usable columns, each parameter's non-implausible range, the shipped point's verdict, the best attainable point when the region is empty (with the `3 / n` upper bound) and, with `--previous`, the relative volume change. A written region is never replaced: a rerun with the same settings is refused before the sample is computed.

When the fit definition declares a `validation` criterion, the emulator must have a passing validation under that fit (`emulators/<id>/validation/<fit identity>/`: at least one record whose verdict is `pass` and none that is `fail`, so validating on further sets does not admit an emulator that failed one; a legacy `validation-<set>.json` is not read), and the region is refused, before the sample is computed, naming the emulator, the fit and the records found, when it has none or a failed one; `--allow-unvalidated` runs it anyway and records `overridden` with the reason. With no criterion the emulator is `not judged` and the command proceeds. The result is printed as one line and recorded under `validation` in `region.json` (`status` `passed`, `not judged` or `overridden`, the `records` with each file name, SHA-256 and verdict, and the `reason` of an override). `--posterior` is gated once, by `region`.

The volume fraction's 95% interval is the Monte Carlo error of the Sobol sample for this emulator only (the region prints and records it as `volume.interval_scope`, "sampling only, this emulator"): it does not include the emulator's own uncertainty or the difference between two emulators. With `--previous`, a fit that declares `wave_stop_change` also has the change line state `stopping rule (change below X): met` when the absolute relative change is strictly below it and `not met` otherwise (an undefined change is `not met`), recorded as `stop_below` and `stop_met` in the `change` block; it is reported only, and the exit status, the files written and `--propose-wave` do not depend on it. When fewer than three columns are usable the command prints `warning: ...` and records it under `warnings` (an empty list otherwise): with fewer than three the second-largest `I` is the smaller of two columns, or the only one, so a point matching one column can pass. `report` prints the stored warnings and stop-rule line in its region section. An emulator whose training sets no longer give its recorded identity is refused naming each changed row as `<set>/<row id>` (the first ten, the rest counted) with the instruction to run the missing or stale rows and refit; when the rows are the same, the refusal names a changed reduction, column transform or training code instead.

- `--propose-wave NAME --runs N --holdout N` stores the proposed sets `NAME` and `NAME-holdout`, drawn from the non-implausible sample, for `run --set` and `emulate --validate`; a refused wave stores neither. Give it in the call that writes the region, and give each wave's region a new `--seed`, since the same seed draws the same points and can repeat earlier waves' run keys.
- `--posterior` also samples the posterior inside the region (a Gaussian likelihood with the implausibility's variances, each statistic's weight on its chi^2 term; a flat prior in the unit coordinates on the non-implausible region, the whole box when it is empty) with an affine-invariant ensemble sampler (stretch move), until every sampled coordinate converges and the retained draws reach `--min-draws`, or `--max-steps`. A coordinate converges when its effective sample size reaches `--ess`, the retained chain is at least 50 times its autocorrelation time `tau`, and its split R-hat is at most 1.1; the ESS target alone would be met at about 18 `tau` with 56 walkers. The split R-hat is a second guard, independent of `tau`: comparing the walkers and the halves of each walker, it also catches walkers that keep to separate modes and a mean drifting within every walker (the 1.1 guards against those; it is not a statement of precision). It samples the searched parameters and, as its last coordinate, the inert coordinate, flat on its unit range: the region conditions it at `--inert`, the posterior does not, so its width and flags show how much the emulator responds to an input no run file carries. A point is inside the prior when it is non-implausible at its own sampled inert value, so the posterior's draws can reach searched values outside the region's ranges and bounding box, which are judged at `--inert`. The walkers default to 4 times the sampled coordinates (56 for 13 searched parameters) and must be at least twice them. Each start takes its searched values from a distinct point of the region's sample and its inert value from a uniform draw, redrawn up to 20 times while the start has no posterior density and then set to the region's `--inert`; the number set so is recorded, and a posterior where fewer than half the starts keep a drawn value is refused. A coordinate's effective sample size (ESS) is the retained draws (steps after the burned first half, times walkers) over its integrated autocorrelation time `tau`, estimated from the walker-averaged autocorrelation function with every moving walker centred on one mean over the moving walkers and retained steps and normalised by their pooled variance (a walker that never moves counts as fully correlated), with Sokal's automatic window (`c` = 5); a `tau` whose window is not found within the chain is a lower bound and a shortfall, and a coordinate in which any walker never moves is always a shortfall. `posterior.json` records, per coordinate, its retained steps over `tau` and its split R-hat (the potential scale reduction factor over the two halves of every walker's retained chain; `null`, and a shortfall, when a half never moves or fewer than 4 steps are retained), and each shortfall names every condition it misses; `settings` records the two thresholds (`min_chain_taus`, `rhat_max`). It writes `posterior.json` and `posterior-draws.npz` beside `region.json` and prints each sampled coordinate's ESS, split R-hat, mean, mode and central intervals (0.68, 0.9, 0.9974), the pairs with `|r| > 0.5`, any shortfall and, with `--truth` (each searched parameter's value in physical units, and optionally the inert coordinate's, YAML or JSON), its CDF value on the whole chain and each half. `posterior.json` (format 2) lists the searched parameters under `searched`, and the inert coordinate's name and column in the chain (the last) under `inert`; `benchmark` and `report` refuse a posterior of another format (refit the emulator and compute a new region with `--posterior`). `benchmark`, and `report --region`, need the posterior.
- Cost of `--max-steps`. Every step counts and the first half is burned, so 50 `tau_max` retained (`tau_max` the largest autocorrelation time) takes about `100 x tau_max` steps; at 56 walkers that binds before `--ess 1000`, which needs about `2 x 1,000 x tau_max / 56`, 36 `tau_max`. The default 300,000 steps converge for `tau_max` up to 3,000. Convergence is checked at the end of a 500-step chunk, the first after one chunk and each later one at least 1.25 times the steps of the last (`check_factor` in `posterior.json`'s `settings`), so a chain stops up to about a quarter after the steps it needs, and never before the retained draws reach `--min-draws` (at 56 walkers the default 200,000 need at least about 7,143 steps, whatever `tau_max`). A chain that runs to the limit holds every step in memory, 300,000 steps x 56 walkers x 14 coordinates x 8 bytes, about 1.9 GB, and the run's peak is about 4 GB (scaled, not measured: the chain and its log posterior, the copy made when their buffers last grow, which double as the chain lengthens, the summaries' copies of the draws and one check's per-coordinate arrays), and it takes about 200 minutes for 13 searched parameters: that time is scaled, not measured, from the measured 40 minutes of a chain run to 60,000 steps with the same emulator, the sampler's work being linear in steps (each check re-analyses the whole retained chain, which the geometric spacing keeps to a small fraction more). `posterior-draws.npz` stores the retained chain thinned to at most 30,000 steps (every k-th, `k` recorded as `convergence.stored_thinning`, 5 at the default limit; the summaries and diagnostics use the whole retained chain), so it holds up to 30,000 steps x 56 walkers x 14 coordinates x 8 bytes, about 190 MB, as before.

- **0**: the region is written (an empty one included), the wave stored and the posterior written when asked (a posterior short of its targets included, its shortfall printed and recorded).
- **1**: a check definition given as the fit definition, an unknown, altered or stale emulator, one of another reducer set or inputs, no usable masked column, an invalid `--substeps`, `--n`, seed, `--inert`, `--walkers`, `--posterior-seed` or `--truth`, a region already written with these settings, a `--previous` region unreadable, of another fit or SubSteps, or holding a field that is not finite or in range (refused before anything is written), wave or posterior options outside their form, a wave from an empty region or one with too few points, a wave set name refused or already stored, fewer distinct starts than walkers, fewer than half the starts keeping a drawn inert value, a fit that declares a validation criterion with an emulator that has no passing record or a failed one under it (without `--allow-unvalidated`) or a record of the fit that cannot be read, a locked store.
- **2**: a usage mistake (a negative seed, or a count below 1).

### benchmark

```text
benchmark --spec S --fit F --emulator ID --region DIR [--seeds 1,2,3] [--size N]
          [--generations 12] [--starts 3] [--start-separation 1] [--polish-max-iterations 40]
          [--polish-max-runs 240] [--workers 8] [--score-margin 2] [--score-fraction 0.05]
          [--width-threshold 0.70] [--r-threshold 0.5] [--allow-unvalidated]
```

Runs three searches with distinct seeds on the real model over the whole unit cube of the searched parameters (a search may leave the region and its bounding box, which `benchmark.json` records for information). A search is a particle swarm started from the posterior's draws (their searched coordinates; the inert coordinate the posterior samples is no run-file parameter and is left out, as it is from the agreement), followed by trust-region polishes of several of its own points. Each run is scored on its stored reduction:

```text
score = sum_s w_s sum_{k in mask(s)} (y_k - z_k)^2 / (sigma_obs_k^2 + sigma_disc_s^2 + V_k)
```

An empty mass-function bin is scored at its count floored at 1; any other column without a value scores `+inf`.

Each swarm's first move starts from velocities toward the other starts: each particle's starting velocity is half the distance from its start to another particle's start, chosen at random (zero with one particle). The posterior-drawn starts fill a region of a few percent of the box, and a first move scaled to the whole box would throw them out of it.

After its generations, each search polishes `--starts` (k, default 3) of its own swarm points, chosen by the polish start rule: lowest score first, each at least `--start-separation` gate units (default 1; the agreement's metric, a constrained parameter's difference over its posterior 68% width, widths floored at 0.05 of the range) and 0.05 of the range from every start already taken. Fewer qualifying points is a shortfall, recorded. Each polish is a trust-region Gauss-Newton on the weighted residuals `sqrt(w_s) (y_k - z_k) / sqrt(sigma_obs_k^2 + sigma_disc_s^2 + V_k)`, whose sum of squares is the score, with a linear model regressed on the polish's own evaluations near its iterate (never on another polish's, another search's or the store's other runs). Its first batch re-reads its start (the same run, so no new one); then each iteration runs at most one repair batch of `2 D` points (when its model is not supported in every direction) and one ladder of four trial steps, `D` the searched parameters of non-zero width. It stops converged at its smallest radius, or at `--polish-max-iterations` (default 40, at most 49) or once it has made `--polish-max-runs` runs of its own (default 240), both checked at the end of an iteration, so a polish costs at most `polish-max-runs - 1 + 2 D + 4` runs; its stop reason is recorded with the state it stopped in. A search's best is the lowest score of all its own evaluations, swarm and polishes, and the agreement (its null control uses the generation-1 bests instead, below) and every reported score use it.

The three searches advance together in rounds: each search's generation `g` is one round, then each round holds the next batch of every polish not yet stopped. A round's batches are stored and run through the store together, under one lock, each distinct run once (stored keys reused, a failed one reused as a failure); a stored set of the same name with other points refuses the whole round. A generation is the proposed set `sw-<g>-s<seed>-gNN` and start `j`'s polish batch `sw-<p>-s<seed>-k<j>-pNN`. `<g>` hashes the fit, the region and posterior files and the swarm's settings (its box, the unit cube, included); `<p>` hashes `<g>`, the polish's method, version and constants, the start rule's version, separation and floors, the width threshold and the posterior file, but not k, the caps or the metric version (a change to the start rule's distances takes a new start rule version), so a benchmark at another k or caps reuses the sets and runs it shares with an earlier one. A batch with nothing new is never stored and takes no number.

The best run of all is labelled consistent or outside by the fit's cut applied to the second-largest implausibility of its real values (no emulator variance), its score is broken down per statistic, `best.on_face` records for each searched parameter whether its unit coordinate lies on a face of the search box (`lower` at most 0.01, `upper` at least 0.99, else null; printed as one line naming the parameters on a face, or `no parameter on a face`), and the searches' agreement is judged: the best scores within `--score-margin` plus `--score-fraction` times the lowest, and each constrained parameter's best values within its posterior 68% interval width (a parameter is constrained when its posterior 90% width is at most `--width-threshold` of its searched range, degenerate when its `|r|` with another exceeds `--r-threshold`). The widths, the classification and the agreement come from the summary `posterior.json` records over the whole retained chain; the stored draws, thinned when that chain is long, give the swarms' starts only. It writes `<store>/benchmarks/<fit id>-<settings hash>/benchmark.json` (format 3), whose settings hash also covers the search's settings (the domain, `unit_cube`, the start rule's version, k, separation, floors and metric version) and the polish's (method, version, constants and caps), the particle start rule's version, the executable, the trees, the reducer set and the scoring code. It records per search its polish starts and shortfall, each polish's sets, inert seeds, runs, iteration records and stop record, where its best came from, and its history in canonical order (the swarm by generation and row, then each start by batch and row), each evaluation with its `phase` (`swarm` or `polish`), its start, batch and role (a polish point has no generation). Its content is deterministic in its inputs, and each input file is recorded by one canonical spelling, so a rerun naming the same files differently writes the same bytes; a rerun on a full store makes no run and leaves the file unchanged (the last line reads `unchanged (already written)`). A benchmark written before the domain was recorded has another settings hash, so a rerun of the same inputs writes a new directory and leaves the old file as it is. A written `benchmark.json` is never replaced: a rerun whose content differs stops after its searches (exit 2), naming the file and the differing fields. The content differs when a library is upgraded (the file records the numpy and scipy versions), when the fit file's bytes change (its SHA-256 includes its comments), when the spec or fit file is at another path (another checkout), or when a later version of the code records a new field; to rerun, move the old benchmark directory aside. `check`, `confirm` and `report` read format 3 files only and refuse any other version.

The agreement has a null control: the same rule, with the same thresholds, applied to each search's start-batch best (its lowest-score point of generation 1, the earliest on a tie), so its allowance is `--score-margin` plus `--score-fraction` times the null's own lowest score. It is recorded as `agreement.null` (the same fields as `agreement`) beside `agreement.vacuous`, which is true when the searches agree and either the null also agrees (the start batches already agreed, so the agreement shows nothing about the search) or no parameter is constrained (only the scores are judged); a gate that does not agree is never vacuous. `benchmark.json` also records a `verdict`: `searches` (`agree` or `disagree`), `differ` (`scores` and each parameter that differs), `vacuous`, `vacuous_reason` (`null control agrees`, `no parameter constrained` when both hold, or null) and `best` (the best run's label, or null when no run has a score). The command prints it as one line after the agreement lines, starting `benchmark verdict:`. The posterior's convergence is recorded, not enforced: `posterior.convergence` holds `converged`, `draws_short` and the `shortfall` (each coordinate's `name` and `kinds`) from the `posterior.json` read, and the command prints `posterior: converged` or `posterior: not converged` followed, in brackets, by the coordinates short and/or `too few draws` (both can print); a posterior written before the shortfall recorded its conditions gives `kinds` null; a benchmark never refuses an unconverged posterior.

When the fit definition declares a `validation` criterion, the emulator must have a passing validation under that fit (`emulators/<id>/validation/<fit identity>/`: at least one record whose verdict is `pass` and none that is `fail`; see `region`), read when the benchmark starts and not taken from the region, so a validation that failed after the region was computed refuses it; it is refused, before any set is stored, naming the emulator, the fit and the records found, when the emulator has none or a failed one, and `--allow-unvalidated` runs it anyway and records `overridden` with the reason. With no criterion the emulator is `not judged` and the benchmark proceeds. The result is printed as one line and recorded under `validation` in `benchmark.json` (`status`, the `records` with each file name, SHA-256 and verdict, and the `reason` of an override). Since `benchmark.json` records the live gate result, a later `emulate --validate` that adds or removes a record under the fit makes an otherwise identical rerun differ from the written file, and it stops under the never-replace rule (move the old benchmark directory aside).

- **0**: every run succeeded and `benchmark.json` is written, whatever its verdict (a verdict is an answer, not a failure).
- **1**, before any set is stored: a region directory without `region.json`, `posterior.json` or `posterior-draws.npz`, a region of another fit, emulator, spec file, reducer set or searched parameters, a posterior that is not its region's, of another format version, spec file or fit, of other searched parameters or of another inert coordinate or column, with levels that are not distinct numbers in (0, 1), with summary rows that are not the searched parameters then the inert coordinate, with a malformed summary (a missing or non-numeric value, an interval's unit pair not ordered inside [0, 1]) or with draws of fewer than two steps or not finite unit points, an unknown or altered emulator, a stale emulator (its recorded training identity is not the one its training sets give under the current code), a fit that declares a validation criterion with an emulator that has no passing record or a failed one under it (without `--allow-unvalidated`) or a record of the fit that cannot be read, a tree type the bench cannot name, `--seeds` not three distinct seeds up to 9999999999, `--generations` above 99, `--starts` below 1, a `--start-separation` that is not a positive number, `--polish-max-iterations` outside 1 to 49 (its batches are numbered `-p01` to `-p99`), `--polish-max-runs` below 1, a threshold out of range, a locked store.
- **2**: a binary the store's lineage does not list (naming `adopt`, before any set is stored); a run failed or had no reduction (`benchmark.json` is still written, listing it; to retry, run a new benchmark with new `--seeds`); a round stopped (possibly before any set is stored, as for a run-time input edited after the emulator check: a lock taken between rounds, a stored set that differs from the one recomputed now, a fatal run error, or a rebuild (another binary, even one of the store's lineage), changed trees, reducer edit or run-time input (`simulation_info.yaml` or a model data file, to be restored, or the benchmark run in a new store) between the emulator check and a round, or between rounds), with the seed, the generation or start and polish batch, and the reason named; an interruption; after its searches, a `benchmark.json` already there with other content. In those `benchmark.json` is not written; stored sets and runs remain and are reused.

### check

```text
check --spec S --check C (--run KEY | --benchmark <benchmark.json>)
```

Compares one stored run, named by its key or as the best run of a `benchmark.json` of the same spec file, with a check definition's held-back statistics. Per observed point `p` (every matched table row its own point), the residual `(y - z_p) / sqrt(sigma_p^2 + sigma_disc^2 + V)` and its chi^2 (a point whose column has no run value, after the count floor, has chi^2 `+inf`); per statistic, the chi^2 per point and the points beyond 3 sigma against the thresholds (chi^2 per point at most 1.5, no point beyond 3 sigma), and the masked columns without real data. It writes `<store>/checks/<check id>-<run key>/check.json`, never replaced: a rerun giving the same content but for the source paths writes nothing, and one giving other content is refused.

- **0**: `check.json` is written or already holds the same content, whatever the verdicts.
- **1**: a fit definition given as the check definition, a `--run` that is not 64 lowercase hex digits, a `--benchmark` unreadable, of another layout, spec file or set of searched parameters or without a best run, a run not stored, verified and reduced under the spec's reducer set, a run whose latest attempt records run-time inputs other than the current ones (naming the role; a run that records none is checked as before), a `check.json` holding other content, a locked store.
- **2**: a usage mistake (both or neither of `--run` and `--benchmark`); a `simulation_info.yaml` or model data file that cannot be read for the run-time-input comparison.

### confirm

```text
confirm --spec S --fit F --benchmark <benchmark.json> --box FIRST,LAST [--timeout-s 900]
```

Re-runs a benchmark's best point on another box of tree files (the whole Millennium box, `0,511`, say) and compares it, column by column, with its run on the spec's box. `--fit` is the fit definition the benchmark ran under (its identity must be the benchmark's, or the command is refused before anything is stored, naming both). The `benchmark.json` must be the one the store holds in its directory (any spelling of that file is accepted). The point is checked to map to the recorded values and, on the spec's box, to the benchmark's best run key, then stored as the one-row proposed set `cf-<h>` and run on the spec with its box replaced (its own run key and reducer set; a failed earlier attempt is retried). Each column's difference (box run minus spec-box run) is given in three units: `difference` in the column's output units (dex for the built-in kinds), `difference_sigma` in units of the larger noise sigma and `difference_obs_sigma` in units of the fit's observational sigma (null for a column the fit does not mask, where that sigma is 0, or when either run has no value). A column floored in either run is listed with its flag but left out of its statistic's summary: `compared` counts the columns valued in both runs and not floored in either, `floored` counts those left out, and the largest difference in each unit (`largest_abs_difference_sigma`, `largest_abs_difference` and `largest_abs_difference_obs_sigma`, each with its column) is taken over the compared columns. Both runs are scored under the fit (`scores.spec_box` and `scores.box`: the total, the per-statistic parts and the floored columns, by the benchmark's own score), and the totals are printed. The comparison is written to `<store>/benchmarks/<the benchmark's directory>/confirm-<h>.json`, never replaced: a rerun giving the same comparison writes nothing. The comparison rule is versioned (`rule_version`, 2) and is part of `<h>`, so a confirmation written under another rule version is a different file and set beside this one, never over it.

- **0**: the run is verified and reduced, and `confirm-<h>.json` is written or already holds the same comparison.
- **1**, before the set is stored: a box outside the simulation's files or equal to the spec's own, a `--fit` unreadable or of another identity than the benchmark's, a `--benchmark` file unreadable, of another layout or spec file, without a best point or not the store's own, a point the spec no longer maps to the recorded values or no longer plans to the best run key (changed tree files or template since the benchmark), a best run not stored, verified and reduced, or recorded under other run-time inputs, run-time inputs that change while confirm prepares its run, a tree type the bench cannot name, a `confirm-<h>.json` of another executable, inputs or reducer set or not a confirmation file, a locked store.
- **2**: a usage mistake (`--fit` missing, `--box` not two comma-separated non-negative integers, or `--timeout-s` not positive, each before anything is stored); a missing executable or unreadable input; a binary the store's lineage does not list (naming `adopt`, before anything is stored); after the set is stored, a failed or unreadable run, a run made under other run-time inputs than the best run (a file edited during the command; no comparison is written), a lock or refusal between steps, a binary replaced between its preparation and its run (even by a member of the lineage; nothing is run), a changed input, an interruption, or a `confirm-<h>.json` holding another comparison.

### rescore

```text
rescore --spec S --fit F2 --emulator ID [--n 131072] [--seed 0] [--substeps N]
        [--allow-unvalidated]
```

Answers the benchmark's question again for a second fit definition with no new Mimic run: it recomputes F2's region on the emulator in memory (nothing written under `regions/`), scores every stored run compatible with F2 (every run-key field but the searched parameters' values as the spec gives them now: the model and simulation, the box, the SubSteps value, the executable, the inputs, the run-time inputs its latest attempt records (when it records them; the current ones are written under `compatible_with.run_inputs`), every held-fixed run-file value; and a reduction under the spec's reducer set), counts the incompatible runs by reason, chooses the best candidate and labels it by F2's consistency rule. It writes `<store>/rescores/<fit id>/rescore.json`, which a rerun replaces (its content changes as the store gains runs), with the store's run count before and after.

When the fit definition declares a `validation` criterion, the emulator must have a passing validation under that fit (`emulators/<id>/validation/<fit identity>/`: at least one record whose verdict is `pass` and none that is `fail`, so validating on further sets does not admit an emulator that failed one; a legacy `validation-<set>.json` is not read), and the rescore is refused, before any region is computed or run scanned, naming the emulator, the fit and the records found, when it has none or a failed one; `--allow-unvalidated` runs it anyway and records `overridden` with the reason. With no criterion the emulator is `not judged` and the command proceeds. The result is printed as one line and recorded under `validation` in `rescore.json` (`status` `passed`, `not judged` or `overridden`, the `records` with each file name, SHA-256 and verdict, and the `reason` of an override). A passing record under another fit definition does not count: `rescore` under F2 needs `emulate --emulator ID --validate SET --fit F2`.

- **0**: `rescore.json` is written (no candidate, or an empty region, included).
- **1**: an unknown or altered emulator, one of another reducer set or inputs, a stale emulator, a fit that declares a validation criterion with an emulator that has no passing record or a failed one under it (without `--allow-unvalidated`) or a record of the fit that cannot be read, an invalid `--substeps`, `--n` or seed, a tree type the bench cannot name, a locked store. A run whose record's attempts cannot be read is counted among the incompatible runs, and the scan goes on.
- **2**: a usage mistake; a missing executable or unreadable input; a binary the store's lineage does not list (naming `adopt`; nothing written); the store's run count changed during the rescore (nothing written).

### report

```text
report --spec S --fit F --out DIR [--sensitivity FILE] [--region DIR] [--benchmark FILE]
       [--check FILE] [--confirm FILE] [--width-threshold 0.70]
```

Writes up the stored outputs, with no emulator fit and no Mimic run: `report.md` (the parameter table, with each searched parameter's description and reason from the package's `parameter_ranges.yaml`, its range and scale, its posterior 68% and 90% intervals, non-implausible range (judged at the region's inert value), 90% width as a fraction of its searched range and its constrained and degenerate flags, a last row for the inert coordinate the posterior samples, judged against the searched parameters and never making one degenerate, and the held values; the shipped point's implausibility and posterior CDF values; the sensitivity summary matrix, a row per statistic and a column per searched parameter, each cell the column with the largest total index for that parameter (its index, direction, range and label, and the range in `sigma_obs` where the fit masks the column), the parameters grouped by the modules that declare them in the package's `modules/*/module_info.yaml` (read by `metadata.read_parameter_modules`; a parameter no module declares is `ungrouped`), followed by the sensitivity tables; the region and a corner figure; the benchmark's label, score breakdown, consistency, the face of the search box each parameter of the best sits on (when the benchmark records it), agreement, the null control and verdict (when the benchmark records them) and one figure per fitted statistic; the held-back check, with one figure per held-back statistic; the confirmation), `figures/*.png` and `report.json`, under `--out`, which must not exist and may not lie inside the store. Every number is followed by the tag of the one file it comes from, which the report's Sources table resolves to the file's path relative to the store and its SHA-256.

- **0**: `report.md`, `report.json` and the figures are written.
- **1**, before anything is written: an `--out` that exists or lies inside the store, a `--width-threshold` outside (0, 1], an input file unreadable or not of its command's layout, an input whose spec SHA-256, fit-definition identity, reducer-set identity or searched parameters are not the spec's and fit definition's, a region directory without its four files or whose archives are not the ones its JSON records, a posterior of another format version or of another inert coordinate or column, or whose chain is not the searched parameters and the inert coordinate, or whose summary's rows are not the searched parameters then the inert coordinate, inputs that do not belong together (a benchmark of another region, posterior or emulator, a sensitivity analysis of another emulator or not under the store's directory of its emulator, a check of another run than the benchmark's best, a confirmation without `--benchmark` or of another benchmark), a locked store.
- **2**: a usage mistake; an internal error, a fault in rendering included.

### compare

```text
compare --spec S --fit F --a-region DIR --b-region DIR --out DIR [--b-spec S2] [--b-fit F2]
        [--a-benchmark FILE --b-benchmark FILE] [--a-check FILE --b-check FILE]
        [--a-confirm FILE --b-confirm FILE]
```

Sets two calibrations' stored outputs side by side and reports the differences with their noise references, never a verdict, with no emulator fit and no Mimic run: one pair per invocation, side A read with `--spec` and `--fit`, side B with `--b-spec` and `--b-fit` (each defaulting to A's), so each side is checked against its own spec and fit by the readers `report` uses. Each side is a region directory written by `region --posterior` and, for both sides or neither, a `benchmark.json`, a `check.json` and a confirmation. Every difference is B minus A and every ratio B over A; a value with no meaning (a ratio of a zero volume, the Jaccard index of two empty sets, an aggregate over no pair) is null.

The regions are compared by volume fraction, count and 95% interval (the interval covers the Monte Carlo error of the sample for one emulator only, and the comparison says whether the two regions are "like for like", made by one emulator, or not), their difference, ratio and interval overlap, and by the projected-shape total variation `TV = 0.5 * sum |a/sum(a) - b/sum(b)|` of the non-implausible counts on each pair of searched parameters, each against the total variation between two samples drawn from the pooled cell probabilities (`mimic_bench.compare.TV_NULL_DRAWS` draws, a fresh generator seeded `TV_NULL_SEED` per pair; the null's median and 95th percentile), with the median and maximum over the pairs and the number above the null's 95th percentile (a pair with no counts on one side or both is not judged). When both regions have the same `--n`, `--seed` and number of searched parameters they sample the same Sobol points: give the regions to be compared the same `--seed` so their volumes can be paired. The Jaccard index of the two non-implausible sets and an exact conditional 95% interval of the volume difference are then reported (with `m` the points non-implausible in one region only, the Clopper-Pearson interval of the share of those that are B's, mapped to a difference of volume fractions; null when `m` is 0); otherwise the output says "unpaired" and why. The posteriors are compared per sampled coordinate (the inert one included, marked): the intervals each records, their widths and overlap, the shift of the median of the stored draws in A's 68% widths, and the Wasserstein-1 distance of the pooled unit-coordinate draws beside each side's own split-half distance (the first against the second half of the stored steps), the noise reference. The intervals come from `posterior.json` and the medians and distances from the stored draws, so a thinned chain (`stored_thinning` above 1, stated for each side) gives the same intervals and its own medians; the check that the stored draws reproduce a side's recorded intervals is then not computed (it is marked informational with its reason). When both sides give them, the benchmarks are compared by best score and its difference, the distance between the best points in unit coordinates (over every searched parameter and over those both benchmarks judged constrained) and, per parameter, the best points' shift (in unit coordinates and in each side's 68% width), physical ratio, whether each lies inside the other's 90% interval and the face of the search box it sits on, with each side's whole recorded agreement block (and, when it records one, its null control), and no point comparison when a side's best run has no score; the checks by each statistic's chi-squared per point and points beyond the sigma limit (with no differences when the two check definitions are of different identities, and no difference of the points beyond the limit when the sigma limits differ, each side's values kept beside its definition's identity and limits); the confirmations by each statistic's largest absolute difference in sigma and its column, with each side's rule version (a file without one is rule 1) and its boxes as recorded (file range, file counts and volume), and no difference when the rules or any box field differ; and each side's `validation` block (or "not recorded"). A field an artifact was written without is read as absent, never refused.

Writes `compare.json` (every number as `{"value", "from"}`, each `from` tag naming a file of its `files` table with that file's path and SHA-256) and `compare.md` (a headline table, then one table per section, holding no number the JSON lacks) under `--out`, which must not exist and may not lie inside either side's store. It writes nothing to either store and holds each store's lock while it reads, so a store with a command running refuses it.

- **0**: `compare.json` and `compare.md` are written.
- **1**, before anything is written: an `--out` that exists or lies inside a store; fit definitions of another identity; searched parameters of another name, scale or declared range (compared between the two specs); posteriors of other sampled coordinates, inert coordinate or levels; benchmarks of another score rule; pair grids of another shape; a benchmark, check or confirmation given for one side only, or a check or confirmation given without the benchmarks that link it to its run; any input `report` refuses for its side (a file unreadable or not of its command's layout, another spec, fit, reducer set or searched parameters than its side's, a benchmark of another region, a check of another run than its benchmark's best, a confirmation of another benchmark); a locked store.
- **2**: a usage mistake; an internal error.

### predict

```text
predict --spec S --fit F --region DIR [--statistic NAME ...] [--draws 4000] [--seed 0]
        [--confirm K] [--workers 1] [--timeout-s 900]
```

Gives the band the region's emulator predicts for the statistics over the region's posterior and, with `--confirm`, tests that band against real runs at posterior draws, stating the rates and judging nothing. `--region` is a directory of the store's `regions/` written by `region --posterior`, read as `report` reads it (its spec, fit, reducer set and posterior must be the given ones); the emulator is the region's own, re-checked as `region` checks it, so an emulator whose training data have since changed is refused. Its free inputs must be exactly the posterior's sampled coordinates, the searched parameters then the inert one, the rest being what the posterior conditions.

`--draws` distinct rows of the stored chain are chosen by a generator seeded with `--seed` (the stored rows are the draws, every k-th step of a thinned chain; more draws than stored rows are refused), and the emulator is evaluated at them with each draw's own inert value. For each supported column of the statistics named (every spec statistic by default), at each of the posterior's levels, the output holds two central bands: the parameter band, the quantiles of the emulator's mean over the draws, and the predictive band, the quantiles of the equal-weight mixture of `N(mu_i, var_emu_i + nugget)`, which leaves out the run's own noise. A cost line (the draws, the columns and the runs `--confirm` requests) is printed before anything is evaluated. The emulator's unsupported columns of those statistics are listed with its reason and never predicted; a statistic named with `--statistic` that has no supported column is listed the same way and gets no band. `h` hashes the statistics as requested, so a default run and a named one write different files.

With `--confirm K` (at most `--draws`) the first K draws become the proposed set `pr-<h>`, run at the region's SubSteps through the store's one run path, so a stored run is reused and a second call starts none, and a rebuilt executable or a changed run-time input stops it before any run. Three numbers are reported: the rows requested (K), the unique run keys among them (two draws can plan one key) and the runs started, which is printed and never written. Per statistic the output states, beside the nominal rate, the fraction of (run, column) pairs whose value lies inside the central 90% of the predictive mixture (the value's probability integral transform, the mixture's CDF at it, between 0.05 and 0.95) and the fraction with `|z| < 2`, `z = (y - mu_i) / sqrt(var_emu_i + nugget + V_run)` at the pair's own draw, against 0.9545, each with the run-clustered 95% ratio interval (rows that share a run key are one cluster). A column a run has no value for is listed and never judged. The rates are stated and not tested: there is no verdict.

Writes `predict-<h>.json` (`h` hashes the statistics, draws, seed, K, the region's and posterior's SHA-256 and the emulator id) in the region directory, once, under the store lock: the same bytes are left and reported unchanged, other bytes are refused. It records the posterior's `stored_thinning` (`absent` when it records none) and the region's `validation` block (`not recorded` for a region written without one) and never refuses on either. The run store is the only thing it writes besides that file, and only with `--confirm`.

- **0**: `predict-<h>.json` is written or already holds this output.
- **1**: a `--confirm` above `--draws`, more `--draws` than stored rows, a statistic that is not the spec's, a `--confirm` with no supported column to test, a `--region` that is not a directory of the store's `regions/`, a region or posterior that is not the spec's and fit's (another spec file, fit, reducer set, searched parameters or region), an emulator that is stale or whose free inputs are not the posterior's coordinates, a proposed set `pr-<h>` already stored with other rows, a `predict-<h>.json` of other bytes, a locked store.
- **2**: a usage mistake; with `--confirm`, a missing executable, an input or the executable changed after it was read, a run that failed or was interrupted (the runs made stay stored and are reused), an internal error.

### plant

```text
plant points --spec S --rule RULE --seed N [--mapping M] --out FILE
```

`plant points` is the first stage of the planted-truth control: it chooses, by a declared rule and a seed, the parameter vectors at which truths will be planted, and runs nothing. The candidates are the rows of `scipy.stats.qmc.Sobol(d=n_searched + 1, scramble=True, rng=N).random_base2(candidates_log2)`, the searched parameters' unit coordinates in spec order and then the inert control's, drawn as a design set draws them. The shipped point is each searched parameter's default as its unit coordinate. In order, a candidate is accepted when every searched coordinate lies inside `domain` (the inert coordinate is not tested against it), its Euclidean distance from the shipped point over the searched coordinates is at least `shipped`, each `identifiable` coordinate is at least `identifiable` from the shipped value, and it is at least `pair` from every point already accepted; a candidate that would be the first point has the `fixed` coordinate set first, and that coordinate is exempt from `domain` for that point. The search stops at `count` points and is refused, naming how many it found, when the `2 ** candidates_log2` candidates run out. `--seed` is any non-negative integer (derive it from a commit hash to blind the points; the tool does not). `--mapping` is the design mapping version (default: the current one, see `design.py`); the physical values and each point's numerics cell come from the mapping the proposed sets use, and the file records the mapping so a later stage rebuilds the point under it. A point whose numerics cell is not its requested value is refused. `--out` must not exist.

The rule file is YAML read by the strict loader, with no defaults: a missing or unknown key is refused, naming it. `bench/mimic-bench/specs/sage16-plant-rule.yaml` is an example (the values one campaign fixed beforehand), not a default.

| Key | Meaning |
|---|---|
| `identifiable` | A list of searched-parameter names. |
| `points.count` | The number of points, an integer of at least 1. |
| `points.domain` | `[low, high]`, `0 <= low < high <= 1`: bounds the searched coordinates only. |
| `points.min_distance` | `shipped`, `identifiable` and `pair`, non-negative numbers. |
| `points.numerics` | One SubSteps value per point, each inside the spec's SubSteps range (a spec with none is refused). |
| `points.candidates_log2` | An integer from 1 to 24: the number of candidates is its power of 2. |
| `points.fixed` | Optional `{parameter, unit}`: a searched parameter set to `unit` in `[0, 1]` on the first point. |
| `gates` | Optional: ignored by `plant points`. |

Writes `points.json` (`format_version` 1, no timestamps, so one seed gives the same bytes): the spec's and the rule's path and SHA-256, the seed, the `mapping`, the Sobol dimension and number of candidates, the numpy and scipy versions (the scramble depends on them), and per point `P1`, `P2`, ... its `candidate_index`, `unit` and `physical` values of every searched parameter, `numerics`, `u_numerics_drawn`, `inert` and `distances`, then the number of candidates rejected while seeking each point by the first reason that failed (`domain`, `shipped`, `identifiable`, `pair`).

- **0**: `points.json` is written.
- **1**: a `--mapping` that is not a design mapping, an existing `--out`, a spec that cannot be loaded, an unreadable rule file, a missing, unknown or invalid rule key, a rule the candidates cannot meet, a numerics cell that is not its requested value.
- **2**: a usage mistake, an internal error.

## Extension files

Statistic kinds, target kinds, error models, target functions and column transforms are components, registered by name in a registry built for each spec load: first the built-in modules (`statistic_kinds.py`, `target_kinds.py`, `error_models.py`, `statistic_columns.py`, in the order of `builtin_components.py`), then each file the spec's `extensions` list names, in order. A spec can use only what is built in or what its own extension files register. The core decides everything from a component's declared attributes, never from its name.

An extension file is a Python file inside the repository that defines `register(registry)`. The loader refuses a path that does not resolve to a `.py` file inside the repository or whose spelling differs from the names on disk, hashes the file's bytes, executes those bytes, and calls `register`; an exception, a missing `register` or a file that registers nothing is refused (`ExtensionError`, exit 1). An extension file may import the standard library, numpy, scipy and `mimic_bench`, and nothing else (the hash covers only its own bytes). A file that registers a statistic kind may register nothing else, so only reduction-side files reach the reducer-set identity. `specs/extensions/double_schechter.py` is the shipped example: it registers the target function `double_schechter` used by `specs/sham-calibration.yaml`.

The contracts each component is written against are the module docstrings of `mimic_bench/extensions.py` (the registry, the loader, and the statistic-kind contract with its units boundary) and `mimic_bench/component_contracts.py` (target kinds, error models, target functions and column transforms). This manual does not teach writing a component; those docstrings are the reference.

## What invalidates what

Each stored output is keyed or checked by identities that hash what it rests on, so a change invalidates exactly what depends on it:

| Change | Invalidates | What to do |
|---|---|---|
| A rebuilt `./mimic` (the binary's hash) | Nothing once it is adopted: the run keys carry the store's executable (its lineage's origin), not the binary's | `adopt` it: once it reproduces the evidence exactly, every stored run, region, benchmark and rescore stays valid. Until then `run`, `benchmark`, `confirm` and `rescore` refuse it (exit 2). A rebuild whose output differs is refused by `adopt` (exit 1): its runs need a new store (a different `store` in the spec). |
| Changed tree files or scale-factor list (the inputs' hash) | Every run key (the inputs' SHA-256 is in it); a benchmark's directory | New runs (`run` makes them), in a new store: a re-run in the same store leaves the old run listing the row, and training excludes a row listed by usable runs of two executables or two inputs hashes, naming the field, and refuses when no row is left; the rows trained on must share one executable and one inputs hash. A benchmark needs new `--seeds`, since the same seeds reuse the stored sets and stop where a generation diverges; `confirm` refuses a benchmark whose best key the spec no longer plans. |
| A changed value in `simulation_info.yaml` (not a comment, the layout or the two path-valued keys `input.simulation_dir` and `input.snapshot_list_file`), or a changed, added or removed model package data file (a `.cie` cooling table, say) | No run key; every stored run whose latest attempt records `run_inputs` (stored runs that record none are reused as before) | `run` refuses each such key that has a passed attempt as failed, naming the role and both hashes, and runs nothing for it, even with `--retry-failed`, nor for any other key of the command (a key whose attempts all failed, were unverified or were interrupted is re-run under the usual rules instead); training counts its run stale, `rescore` incompatible, `check` refuses it and `confirm` refuses it as its reference, each naming the role; a benchmark stops. Restore the file to reuse the runs, or run in a new store (a different `store` in the spec) for runs under the new file. |
| The template, a switch, a held parameter, a snapshot added to any statistic | Every run key (the run file's SHA-256 is in it) | New runs. Until they are made, `emulate` (its validation included) excludes each row whose stored run is not the one the spec plans now (every run-key field but the executable's and the inputs' hash must match), naming the fields that differ, and refuses naming them when no row is left; `region`, `benchmark` and `rescore`, which re-read an existing emulator's training sets, refuse with a training-identity mismatch when only some rows are stale (re-run the stale rows before refitting) and name the fields only when every row is stale. |
| A statistic's model-side definition (its `select` among it), an extension file registering a statistic kind used, or a bump of the reducer-set code version (due when an edit to the reduction code, `reducers.py`, `reduction.py`, `statistics.py`, `statistic_kinds.py`, `extensions.py`, `observations/mimic_observations.py` or Mimic's two helpers, changes what a reduction computes) | The reducer-set identity, so every stored reduction, every emulator trained on it and everything built on them | `run` re-reduces kept output or re-runs; then refit the emulator and recompute the region. The identity covers the whole statistic set, so adding a selected statistic, or changing a selection, changes it for every statistic of the spec and no stored reduction under the old identity is reused: each run is re-reduced if its output was kept and re-run otherwise, so declare selected statistics before design runs are paid for. A spec without `select` keeps its identity. |
| A changed column transform (an extension file registering a transform used, or an edit to the training code, `statistic_columns.py`, `training.py` or `component_contracts.py`, that changes a column), or a bump of the training code version (due with such an edit to the training code) | The training identity (not the reducer set); the scoring code's SHA-256, which hashes only the training code mapping, moves with a transform extension file or a version bump, not with an unbumped edit to the training code | Refit the emulator (`emulate`) and recompute the region with its posterior (`region --posterior`): `region`, `benchmark` and `rescore` refuse an emulator whose recorded training identity is not the one its training sets give now, and new `--seeds` alone would reuse the stale region. |
| The fit definition, a target, a table or sidecar, an extension file registering a target kind, target function or error model used, an edit to the fit code (`fit_definition.py`, `target_kinds.py`, `error_models.py` or `component_contracts.py`) that changes an observed value or sigma, or a bump of the fit code version (due with such an edit) | The fit-definition identity, so its regions and benchmarks; a bump of the fit code version also moves every check-definition identity, which holds the same fit code, so the stored checks | Recompute the region; a benchmark refuses a region of another fit-definition identity. No new run is needed: none of these is in the reducer-set identity, so no stored reduction changes. |
| A new run in a training set | The training identity of an emulator trained on that set | Refit; `region`, `benchmark` and `rescore` refuse the old emulator. |

**Code versions.** The bench's own reduction, training and fit code is not hashed from its bytes. `mimic_bench/code_versions.py` holds a frozen table of those fourteen files, each with the SHA-256 the stored identities carry, and one version per identity (reducer set, training, fit). An edit to a listed file enters no identity's code mapping unless that identity's version is bumped. The reducer-set identity holds no reduced value, so for a change to what a reduction computes the bump is its only route; the training and fit-definition identities also hold what the code computes (the training data; each observed value and sigma), which such an edit moves directly, bump or not. A bump of the reducer-set version also changes the training identity, which holds the reducer-set identity, and a bump of the fit version also changes every check-definition identity. The bump rule: bump a version when an edit to a listed file would give a different stored reduction, column or score, or a different identity document, for the same inputs; a docstring, comment, formatting or behaviour-neutral refactor edit bumps nothing. `tests/test_code_versions.py` enforces the choice: it fails, naming the file, its identities and the remedies, when a listed file's code (docstrings, comments and layout aside) no longer has the fingerprint the table records, and fails when what an identity's code computes on fixed fixtures moves without a bump. Extension files are still hashed from their bytes as the spec is loaded.

A written `region.json`, `posterior.json`, `check.json` or `confirm-<h>.json` is never replaced: a rerun that would change its content is refused, or (for a region) writes to a new directory. `benchmark.json` is deterministic in its inputs, so a rerun leaves it unchanged and one whose content differs stops (exit 2), and a change to what its runs or scores rest on gives a new directory. A validation record (`validation/<fit identity>/<set>.json`) is replaced by a rerun on the same set under the same fit definition, and `rescore.json` by a rerun.

## Controls and tests

Run the suite from the repository root:

```bash
make tests-bench
```

It runs the unittest suite under `bench/mimic-bench/tests/` through `tests/framework/unittest_runner.py`, so each test case emits a Mimic result marker, as `make tests-converter` does. It is manual and not part of `make tests` (CI runs it), and is independent of `MODEL` and `SIMULATION`. Run it when a change touches `bench/`, the run-file keys the bench writes or verifies, the `RunProperties` or `metadata/version_info.json` fields a run records, the output schema, or `plot/mimic-plot/hdf5_reader.py` or `plot/mimic-plot/output_schema.py`, or `observations/mimic_observations.py`, which the bench imports.

Most tests run no Mimic: they drive the commands with a fake Mimic (a stand-in repository root whose `./mimic` is a test script), synthetic stores and the test spec `tests/specs/mini-store-test.yaml`, and read the checkout's own templates, metadata and tables. **Three classes run the real `./mimic`**: `TestVerificationWithMimic` (`tests/test_capture.py`), `TestStoreWithMimic` (`tests/test_store.py`) and `TestBenchmarkWithMimic` (`tests/test_benchmark.py`, a `benchmark` with a one-iteration polish). They skip, with their reason, unless `./mimic` is an executable built for `sage16` on `mini-millennium` and the test spec's mini-Millennium tree files exist. A skip is not a pass for those paths: build `make MODEL=sage16 SIMULATION=mini-millennium` first to exercise them.

The tests pair known-good with known-bad controls: for example, a refused input exits 1 beside a correct one that is accepted, a stored run is reused beside a changed input that re-keys it, and a held-back statistic is refused by a fit definition beside its acceptance by a check definition. `tests/test_package.py` checks that no file under `mimic_bench/` names a model, parameter, property or paper, and `tests/test_cli.py` that `--help` lists exactly the thirteen commands.

## Limits

- **Two tree types.** The store can name the tree files of `lhalo_binary` and `horizontal_hdf5` runs only; any other `tree_type` is refused before any run. A `horizontal_hdf5` spec runs the simulation's whole file range.
- **Three built-in statistic kinds.** A mass function, a binned median and a density, of properties in mass or `Msun/yr` units; anything else needs an extension file.
- **The emulator's answers describe the emulator.** Sensitivity, the region and the posterior are computed on the emulator, whose validation is judged only against a criterion its fit definition declares (none is built in), and only `region`, `benchmark` and `rescore` read that verdict (`sensitivity` lists it). In the region and the posterior, a point's noise variance is the nearest training run's, an approximation every output states; the likelihood is therefore piecewise constant in it.
- **An emulator is exact to the bytes of its fit.** The same data refitted in another process (more `--workers`, another machine) may round differently and give another id for an emulator whose predictions agree to rounding.
- **Loading an emulator unpickles code.** The bench checks the scikit-learn and joblib versions and every model file's SHA-256 first, but load only emulators the bench wrote into a store you trust.
- **The hash cache trusts size and modification time.** A tree file replaced by one of the same size and modification time keeps its cached SHA-256.
- **Adoption is shown at a few points, on one platform.** `adopt` compares what the spec's statistics retain at its evidence rows, bit for bit, applies no tolerance and is not shown across platforms.
- **A stale lock stays.** A lock left by a crash or SIGKILL is never removed by the bench.
- **The manifest covers runs and designs only**, and is not verified when a command starts: a command recomputes only the lines of the keys it wrote and of the designs, so a directory edited or archived by hand keeps its old lines until a command writes under that key (remove `manifest.sha256` and the next command that writes to the store rebuilds it in full). The analyses' files record the SHA-256 of what they rest on instead.
- **The shipped fit and check definitions are provisional**, and the `sage26` and `sham` specs are checks of the bench, not calibrations; their headers say so.

## Module map

All modules are in `bench/mimic-bench/mimic_bench/`; `mimic-bench.py` is a thin entry that calls `mimic_bench.cli.main`.

| Module | Role |
|---|---|
| `cli.py` | The commands' argument parser, exit statuses and error reporting. |
| `calibration_spec.py` | Loading and validating a calibration spec; the box, SubSteps, parameters, switches, statistics and targets; `with_box`. |
| `yaml_loading.py` | The strict YAML 1.2 core-schema loader and the parameter scales. |
| `metadata.py` | A package's `parameter_ranges.yaml`. |
| `design.py` | Sobol design sets, their CSV, and proposed sets. |
| `runfile.py` | Run files from the template and a design row; the template checks. |
| `store_files.py` | The store's filesystem primitives: the lock, the manifest, atomic writes, the errors and the clock. |
| `store_inputs.py` | The inputs a command hashes before and after it runs, the run-time inputs a record holds, and the store's lineage file. |
| `store_designs.py` | The designs the store holds: set names, proposed sets and their checks, and the stored design. |
| `store.py` | The run store and the `run` command: run keys, the plan and its verification, records, reuse, the round of proposed sets, and the store's lineage of binaries. |
| `adopt.py` | Admitting a rebuilt `./mimic` to a store's lineage by exact re-runs of stored runs (`adopt`). |
| `capture.py` | Verifying a run, naming its tree files, and running `./mimic` in process groups. |
| `provenance.py` | The SHA-256 of the bytes read. |
| `code_versions.py` | The frozen code table of the reducer-set, training and fit-definition identities, their versions and the bump rule. |
| `statistics.py` | Mimic's `hdf5_reader` and `output_schema`, imported from their hashed bytes; a property's unit label. |
| `reduction.py` | Reducing a run to the spec's statistics; the reducer-set identity. |
| `reducers.py` | The pure reducers (mass function, binned median, density, sums) and their units. |
| `extensions.py` | The component registry, the extension loader and the statistic-kind contract. |
| `component_contracts.py` | The target-kind, error-model, target-function and column-transform contracts; a statistic's columns. |
| `builtin_components.py` | The built-in component modules, in registration order. |
| `statistic_kinds.py` | The built-in statistic kinds. |
| `target_kinds.py` | The built-in `table`, `analytic` and `model_run` targets, conversions and witnesses. |
| `error_models.py` | The built-in error models. |
| `statistic_columns.py` | The built-in column transforms: a stored reduction as training values and noise variances. |
| `fit_definition.py` | Fit and check definitions and their identities. |
| `training.py` | Training data from the store; the training identity; one run's columns. |
| `multi_emulator.py` | The multi-output Gaussian-process emulator, its storage and the `emulate` command. |
| `validation.py` | Validating an emulator on a held-out set (`emulate --validate`). |
| `sensitivity.py` | Sobol indices, main effects and their posterior spread (`sensitivity`). |
| `region.py` | Implausibility, the non-implausible region and waves (`region`). |
| `posterior.py` | The likelihood, prior, ensemble sampler and summaries (`region --posterior`). |
| `swarm.py` | The particle swarm. |
| `benchmark_base.py` | What the benchmark modules share: the errors, file names and format versions, defaults, and the reader of `benchmark.json`. |
| `scoring.py` | A run's score under a fit definition and its consistency label. |
| `searches.py` | The three searches: their records, settings, set names and hashes, and the rounds that run them. |
| `agreement.py` | The agreement of the searches' best points on the constrained parameters. |
| `benchmark.py` | The `benchmark` command and `benchmark.json`. |
| `check.py` | The held-back check of a run and the `check` command. |
| `confirm.py` | The confirmation of the best point on another box and the `confirm` command. |
| `rescore.py` | Rescoring the stored runs under a second fit definition (`rescore`). |
| `report.py` | The report, its figures and its sources (`report`). |
| `compare.py` | Two calibrations' stored outputs set side by side, with noise references and no verdict (`compare`). |
| `predict.py` | The emulator's band over a region's posterior and its test against runs at posterior draws (`predict`). |
| `plant.py` | The rule file and the choice of the points truths will be planted at (`plant points`). |

## Documentation Directory

- [README.md](../../README.md): project overview and shortest path to a first result
- [docs/USER-GUIDE.md](../../docs/USER-GUIDE.md): installation, run configuration, output analysis, plotting, and troubleshooting
- [docs/DEVELOPER-GUIDE.md](../../docs/DEVELOPER-GUIDE.md): extending models, modules, simulations, properties, tests, and generated metadata
- [docs/STYLE-GUIDE.md](../../docs/STYLE-GUIDE.md): naming, comments, documentation, metadata, tests, and review conventions
- [observations/README.md](../../observations/README.md): the observational tables and their reader
- [plot/mimic-plot/README.md](../../plot/mimic-plot/README.md): plotting manual
- [convert/mimic-convert/README.md](../../convert/mimic-convert/README.md): merger-tree converter manual
- [VISION.md](VISION.md): what the bench is for, how it is used, its boundary and the principles it follows
- [tests/README.md](../../tests/README.md): test-suite quick reference
