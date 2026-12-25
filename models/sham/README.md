# SHAM Model Package

This package assigns stellar masses, black hole masses or both to halo catalogues by subhalo abundance matching (SHAM): it orders the halos and subhalos of a snapshot by a halo property and hands out masses drawn from a target mass function, the larger masses to the larger values of the property. Scatter in mass, or a black hole mass coupled less than fully to the property, loosens that order; a coupling of -1 reverses it, before any scatter in the mass is added. There is no star formation, gas or merger physics.

A run lists up to four modules, in this order:

| Module | Phase | Job |
|---|---|---|
| [`sham_halo_history`](modules/sham_halo_history/README.md) | `pre_timestep` | Measures the history of every branch: peak velocity and mass, the peak mass at every snapshot, resolution, mergers |
| [`sham_retire_orphans`](modules/sham_retire_orphans/README.md) | `pre_timestep` | Survival module: drops every galaxy whose subhalo is lost |
| [`sham_match_stellar_mass`](modules/sham_match_stellar_mass/README.md) | `post_snapshot` | Gives the rows of each output snapshot a stellar mass |
| [`sham_match_black_hole_mass`](modules/sham_match_black_hole_mass/README.md) | `post_snapshot` | Gives them a black hole mass, in an order that may be correlated with the property instead of equal to it |

The first two run together or not at all, under either driver, and need `model.seed_all_subhalos: true`. Each matching module is optional and needs both of them. Matching needs the whole snapshot at once, so it runs only under the horizontal driver. Startup refuses any other order. See the [Developer Guide](../../docs/DEVELOPER-GUIDE.md#creating-physics-modules) for the model-package pattern and the [sage16 package](../sage16/README.md) for a physics model at production scale.

## Scientific Status

- **Targets.** The shipped runs that match stellar masses alone use one published function, measured at low redshift; the example with both quantities uses made-up targets. A Schechter target applies only to output snapshots inside a declared redshift window (`ShamTargetRedshiftMax`); startup fails if any output snapshot lies outside it. A target may instead be a table with a mass function at one or more redshifts.
- **Scatter.** Each quantity can scatter in log mass at a fixed rank. The target is then deconvolved first, so the scattered masses still follow it, as closely as the deconvolution allows. The shipped runs that match stellar masses alone have zero scatter; the example with both quantities scatters each of them.
- **Halos of the catalogue only.** The rows matched are Type 0 (FoF central) and Type 1 (resolved subhalo). With `model.seed_all_subhalos: true` core creates a galaxy on every halo that inherits none, so every halo of the catalogue has a row. A galaxy leaves the run when its subhalo is lost.
- **No observational parity claim.** The matched rows reproduce their target by construction, within four limits. The halos of the box are a finite sample of it. It holds only inside the target's range of mass, so candidates too many for the target (with scatter, for the deconvolved one) get no mass (status -2). Where the resolved candidates run out before the target does, the ranks below them have no row, so the target is not followed below the mass at which they run out; with scatter, the masses those ranks would have given are missing above that point too. In the `SHAM audit` line, `leakage_log_mass` gives the lowest `log10 M [Msun]` above which missing ranks contribute less than 5% of the fully reconvolved density in every bin. Last, with scatter the deconvolution leaves an error: `reconvolution_dex` gives the largest absolute logarithmic error of the reconvolved function in bins centred more than two scatter widths from both ends of the range and above whose lower edge the target predicts at least one object in the box. It is `unavailable` at zero scatter or when no bin qualifies (`shared/sham_scatter.h`), and it excludes the effect of missing ranks. Nothing here claims that the resulting clustering, satellite fractions or stellar-to-halo relation match observations. The fixture run files use a small synthetic population that is not a complete cosmological volume; what the package does on real boxes is under [Real-Box Measurements](#real-box-measurements).

Each module's README is its exact contract: parameters, properties, statuses, log lines and failure rules.

## Target and Conventions

The target of the shipped runs that match stellar masses alone is the Baldry et al. (2012) GAMA `z < 0.06` double Schechter stellar mass function (Chabrier IMF, stated validity `10^8` to `10^11.5 Msun`):

```text
Phi(M) dM = exp(-M/Ms) [phi1 (M/Ms)^alpha1 + phi2 (M/Ms)^alpha2] dM/Ms
log10 Ms = 10.66, phi1 = 3.96e-3, alpha1 = -0.35, phi2 = 0.79e-3, alpha2 = -1.47
```

with `Ms` in physical `Msun` and `phi` in comoving `Mpc^-3`, both for the paper's `h = 0.7` (`ShamTargetHubble`). Observed stellar masses scale as `h^-2` and number densities as `h^3`, so at init `sham_match_stellar_mass` converts the published values to the simulation's `h_sim` (`Hubble_h`):

```text
log10 Ms_sim = ShamTargetLogMstar + 2 log10(h_obs / h_sim)
phi_i_sim    = phi_i (h_sim / h_obs)^3
```

For micro-Uchuu (`h_sim = 0.6774`) this gives `log10 Ms_sim = 10.68851`, `phi1_sim = 3.58870e-3` and `phi2_sim = 7.15927e-4 Mpc^-3`. The cumulative density is `n(>M) = integral_M^(120 Ms) Phi dM'`; at `h_sim = 0.6774`, `n(>10^8) = 3.031993e-2` and `n(>10^11.5) = 2.793662e-6 Mpc^-3`. Above the published fit range the analytic form is evaluated as written, up to `120 Ms`.

Units at the boundary: the simulation's `BoxSize` is comoving `Mpc/h`, so the comoving density of zero-based rank `r` is `n_r = (r + 0.5) / BoxSize^3 * h_sim^3` in `Mpc^-3` at the simulation's `h`; the rank's mass `M*` is the one with `n(>M*) = n_r`. At zero scatter `n` is the target above and `M*` is the assigned mass. With a scatter of `sigma` dex, `n` belongs to the deconvolved target instead, and the assigned mass is `log10 M = log10 M* + sigma g`, with `g` the row's Gaussian deviate. The assigned mass is physical `Msun`, stored as `StellarMass = M h_sim / 1e10` in Mimic's internal `1e10 Msun/h`.

The target is not extrapolated below `ShamTargetLogMassFloor`. The published validity floor is `10^8 Msun` at `h = 0.7`, which is `10^8.0285 Msun` at `h_sim = 0.6774` (`2 log10(0.7 / 0.6774) = 0.0285` dex), so the shipped floor of 8.0 admits 0.0285 dex below the published validity. The floor is a physical mass at the simulation's `h`. This convention gives `n(>10^8) = 3.031993e-2 Mpc^-3`.

## Candidates and Rank Property

A candidate is a Type 0 or Type 1 row with `ShamVpeak` at or above a completeness floor, set to where the catalogue's subhalos are resolved (`ShamMinVpeak`, 80 km/s for micro-Uchuu) or found at each output snapshot from the particle counts. Candidates are ordered across the whole snapshot, every FoF group together, from the highest value of the property down. Equal values are ordered by a hash of `ShamSeed`, the property and `UniqueGalaxyID`, so the result does not depend on row or FoF order.

The shipped stellar mass runs rank on `ShamVpeak`, the largest `Vmax` a galaxy has had along its branch (Reddick et al. 2013 favour peak circular velocity because it is set before stripping). The histories are accumulated at every processed snapshot, output or not, so the time before the first output snapshot counts. Seven other properties can be ranked on, among them the peak mass, the mass at an early epoch and the sum of the smaller of the two peak masses in each major merger.

## Output Contract

Every halo of the catalogue stays in the output, whatever the matching made of it. Consumers select the rows with a stellar mass by `ShamGhost == 0`:

| Property | Units | Meaning |
|---|---|---|
| `StellarMass` | `1e10 Msun/h` | Assigned stellar mass; 0 on every other row |
| `StellarMassStatus` | dimensionless | 1 assigned; 0 not a candidate; -1 rank property unresolved; -2 resolved, but the intrinsic mass function holds too few objects to reach this rank; -3 not matched |
| `ShamGhost` | dimensionless | 0 where `StellarMassStatus` is 1; otherwise 1 |
| `BlackHoleMass` | `1e10 Msun/h` | Assigned black hole mass; 0 on every other row |
| `BlackHoleMassStatus` | dimensionless | As `StellarMassStatus`, for the black hole mass |

The other properties are the branch histories, below. A run without one of the matching modules leaves that module's properties at mass 0, status -3 and, for the stellar one, `ShamGhost` 1.

The log says what each matching module did: a `SHAM setup` line at startup, then a `SHAM floor` and a `SHAM audit` line at each output snapshot with `rows`, `candidates`, `resolved`, `assigned`, `unresolved` and `beyond` (the count of status 0 is `rows - candidates`), so a target that runs out before the candidates do is reported and never hidden. Several MPI tasks give the masses of a single-process run.

## Halo Histories

`sham_halo_history` writes `ShamVpeak`, `ShamMpeak`, the peak mass as it stood at every snapshot (`ShamMpeakHistory`), the first resolved snapshot, the velocities at the mass peak, whether the branch was ever a satellite, and the sum of the smaller of the two peak masses in each major merger. Its README defines every property and merger rule, and how to read early mass, the epoch of the peak and formation redshift from the history. The README of `sham_retire_orphans` says how to add another survival module; a run with `sham_halo_history` needs exactly one.

`input/sham_mini-millennium.yaml` and `input/sham_mini-millennium-horizontal.yaml` run this pair alone. Neither run assigns stellar or black hole masses: both are 0, both mass statuses are -3 and every `ShamGhost` is 1.

What the catalogue's halo mass and `Len` are, and how its main branch was chosen, differs between simulations: see the section on them in each `simulations/<name>/README.md`.

## Parameters

Each module's README defines the parameters it reads:

- [`sham_halo_history`](modules/sham_halo_history/README.md#parameters): `ShamHistoryMinParticles`, `ShamMajorMergerRatio`. `sham_retire_orphans` takes none.
- [`sham_match_stellar_mass`](modules/sham_match_stellar_mass/README.md#parameters): the seed, the floor and the persistence of the scatter, which both matching modules read; and `ShamStellarMass*` and `ShamTarget*`, its own rank property, scatter and target.
- [`sham_match_black_hole_mass`](modules/sham_match_black_hole_mass/README.md#parameters): `ShamBlackHoleMass*` and `ShamBlackHoleTarget*`.

No parameter is converted through `parameter_units.yaml`; the package has none.

## Package Contents

- `model_properties.yaml`: the masses and statuses of the two matched quantities, `ShamGhost`, and the ten branch-history properties.
- `input/sham_micro-uchuu-ascii-horizontal.yaml`: the fixture run file of the stellar masses (Baldry et al. 2012 target, `ShamTargetLogMassFloor 8.0`, `ShamMinVpeak 80`, and a widened `ShamTargetRedshiftMax 0.2` so every fixture snapshot, `z = 0.1943` to `0.0005`, is matched).
- `input/sham_micro-uchuu-ascii-horizontal-black-holes.yaml`: the fixture with both matching modules, scatter in each and a correlation of 0.7, on made-up targets: a Schechter function for the stellar masses and `input/made_up_black_hole_mass_function.txt` for the black hole masses. It shows how such a run is written; its masses mean nothing.
- `input/sham_micro-uchuu-ascii-horizontal-realdata.yaml`: the real 100 Mpc/h micro-Uchuu box through `micro-uchuu-ascii-horizontal`'s own dataset (horizontal HDF5 version 3, converted from Consistent-Trees ASCII), with the module settings of `sham_micro-uchuu-horizontal.yaml` (one output epoch, snapshot 49); it names no `simulation.config`, so it reads the real dataset behind the package's `snapshots` link rather than the committed fixture.
- `input/sham_micro-uchuu-horizontal.yaml`: the real 100 Mpc/h micro-Uchuu box (horizontal HDF5 version 3) with `snapshot_list: [49]` (`z = 0.0005`), `ShamTargetRedshiftMax 0.1` and `ShamMinVpeak 80`. Snapshot 49 has the lowest redshift and is closest to the GAMA sample. Snapshots 46, 47 and 48 (`z = 0.093`, `0.046` and `0.022`) also satisfy the window and could be listed, so one epoch is a choice, not a consequence of the window.
- `input/sham_mini-millennium.yaml` and `input/sham_mini-millennium-horizontal.yaml`: the histories alone on mini-Millennium, under the vertical and the horizontal driver, at eight output snapshots.
- `parameter_ranges.yaml`: the ranges the calibration bench reads.
- `modules/`: the four modules, each with its README and tests.
- `shared/`: the method, each file with its definitions in the header: the histories (`sham_history`), the order rule (`sham_pipeline`), the candidates (`sham_population`), the rank properties and the ordering (`sham_rank_property`, `sham_ranking`, `sham_random`), the targets (`sham_mass_function`, `sham_target_table`), the deconvolution (`sham_scatter`), the assignment (`sham_assignment`), and the parameters and steps the matching modules have in common (`sham_matching`).
- `modules/_tests/`: the package's C test fixture `sham_test_fixtures.h`, the unit tests of the shared files and the integration test of the history pipeline.
- `plots/`: nine snapshot figures for `mimic-plot.py` (no evolution figures; the registry in `plots/figures/__init__.py` is the source of truth), run with `mimic_venv/bin/python plot/mimic-plot/mimic-plot.py --param-file models/sham/input/sham_micro-uchuu-horizontal.yaml` on that run's output (see [Plots](#plots)).

## Build, Run, and Test

Matching runs are horizontal-only. Build and run both fixtures from the repository root because `simulation.config` is repository-relative. The stellar-only run writes `output/sham-micro-uchuu-ascii-horizontal/` and the two-quantity run writes `output/sham-micro-uchuu-ascii-horizontal-black-holes/`:

```bash
make MODEL=sham SIMULATION=micro-uchuu-ascii-horizontal
./mimic models/sham/input/sham_micro-uchuu-ascii-horizontal.yaml
./mimic models/sham/input/sham_micro-uchuu-ascii-horizontal-black-holes.yaml   # both masses, made-up targets
```

The history-only run needs the mini-Millennium trees and no horizontal data; output lands in `output/sham-mini-millennium/`:

```bash
make MODEL=sham SIMULATION=mini-millennium
./mimic models/sham/input/sham_mini-millennium.yaml
```

Validation and the tests:

```bash
make MODEL=sham SIMULATION=micro-uchuu-ascii-horizontal validate-modules lint-parameters check-generated
make tests-snapshot-global-sham
```

`make tests-snapshot-global-sham` builds the fixture pair as a test build and runs every unit test of the package and the integration tests of the two matching modules, then builds `mini-millennium-horizontal` and runs the integration test of the history pipeline. `make tests-snapshot-global` includes it. The integration tests run the executable on the committed fixtures and compare every row with values calculated from the definitions or, for the histories, worked out by hand; one uses the shipped fixture run file with only its output directory changed. The micro-Uchuu fixture has one Type 1 galaxy, which is matched at snapshots 4 and 5; the unit tests match more of them on synthetic rows. The executable cases report NA (not applicable) under `MODEL=sham` with a simulation other than their fixture's. The published-coefficient check reads the shipped run file under any simulation.

The real-box run needs the micro-Uchuu horizontal dataset (`simulations/micro-uchuu-horizontal/snapshots`) and its own build:

```bash
make MODEL=sham SIMULATION=micro-uchuu-horizontal
./mimic models/sham/input/sham_micro-uchuu-horizontal.yaml
```

## Plots

The package registers nine snapshot figures and no evolution figures (`plots/figures/__init__.py` is the source of truth). The figures of stellar mass (`stellar_mass_function` and the three `sham_*` figures) need the output of a run that lists `sham_match_stellar_mass`; they select the sample with `ShamGhost == 0` and read stellar mass as `log10(StellarMass * 1e10 / h)` in physical `Msun`. `black_hole_mass_function` needs a run that lists `sham_match_black_hole_mass`; it selects the rows with `BlackHoleMassStatus == 1` and reads `log10(BlackHoleMass * 1e10 / h)`. A figure without a row to draw is skipped with its reason. Run them on the real-box output:

```bash
mimic_venv/bin/python plot/mimic-plot/mimic-plot.py \
  --param-file models/sham/input/sham_micro-uchuu-horizontal.yaml
```

| Figure | Content |
|---|---|
| `stellar_mass_function` | The sample's stellar mass function against the run's target and the Baldry et al. (2008) band |
| `black_hole_mass_function` | The mass function of the matched black holes against the run's target |
| `sham_stellar_halo_relation` | Stellar mass against `ShamMpeak` and `ShamVpeak`, centrals (Type 0) and satellites (Type 1) separately, with the running median and 16th-84th percentile band |
| `sham_satellite_fraction` | The Type 1 fraction of the sample against stellar mass (the model keeps no Type 2 rows) |
| `sham_correlation_function` | `xi(r)` by stellar-mass threshold (profile key `mass_thresholds`, default `10^10` and `10^10.5 Msun`) from the shared `correlation_function` helper, each sample labelled with its number density; needs the whole box |
| `halo_mass_function`, `spin_distribution`, `velocity_distribution`, `spatial_distribution` | Halo diagnostics, as in `halos-only`, but that `velocity_distribution` has its own bins, normalisation and label |

Both mass function figures draw the target as the module builds it, per comoving `Mpc^3` and per dex at the simulation's `h`; with scatter the masses are meant to follow that function, not the deconvolved one. A double Schechter target is converted to the simulation's `h`, drawn from the quantity's `...TargetLogMassFloor` (the dotted line) to `120 M*`. A table target is drawn over its own masses, converted as its header declares, at the redshift the module reads it: the output's own for `...TargetRedshift: snapshot`, otherwise the fixed one. A table's path is taken from the directory the plotter is run in, so run it from the directory Mimic was started in; if the table cannot be read, or its name is a number that the run file does not quote, the legend says so and the figure has no target line, as it has none for a redshift outside the table. The plotter reads `h`, the snapshot list and the box size from the simulation package, or from the file that `simulation.config` names, and ignores a run file that overrides them under `simulation.cosmology`, `input.snapshot_list_file` or `simulation.box_size`. For such a run, which the module matched with the run file's values, both figures use the package's `h` to convert the target and the model's masses and densities, its snapshot list for the redshift at which a table with `...TargetRedshift: snapshot` is read, and its box size for the volume that divides the model's counts. The shipped run with both kinds of target is the black hole fixture run:

```bash
mimic_venv/bin/python plot/mimic-plot/mimic-plot.py \
  --param-file models/sham/input/sham_micro-uchuu-ascii-horizontal-black-holes.yaml
```

The two figures share `plots/figures/matched_mass_function.py`, so a further matched quantity gets a figure of its own from a `MatchedQuantity` entry there, a module like `black_hole_mass_function.py`, and its registry and profile entries. The profiles are `plots/profiles/default.yaml` and `micro-uchuu-horizontal_plot_profile.yaml`.

## Adapting This Package

This section is for a developer who knows C and has built Mimic once. It describes how the package is built for change and gives four recipes. Names that you are to make up are marked **(made up)**; every other path, name, target and command exists as written.

### Before You Start

Run every command from the repository root, with the virtual environment first on `PATH`. A file path that starts with `shared/`, `modules/`, `input/`, `plots/` or `model_properties.yaml` is relative to `models/sham/`. `./scripts/first_run.sh` creates the environment if you have not got one.

```bash
export PATH="$PWD/mimic_venv/bin:$PATH"
export PYTHONDONTWRITEBYTECODE=1   # no __pycache__ inside a package
```

A build holds one model package and one simulation package, so give the same `MODEL=` and `SIMULATION=` to every `make`. The recipes work on the committed fixture `micro-uchuu-ascii-horizontal`: three small forests over six snapshots, which needs no data of your own. Its masses mean nothing; it shows that the machinery does what you meant.

These are **the standard commands**, which every recipe refers to:

```bash
make MODEL=sham SIMULATION=micro-uchuu-ascii-horizontal
make MODEL=sham SIMULATION=micro-uchuu-ascii-horizontal validate-modules lint-parameters check-generated
make tests-snapshot-global-sham
make check-docs check-format
```

`make` generates code from the YAML metadata before it compiles, so a changed property or module needs no separate step. `make tests-snapshot-global-sham` builds test binaries and, when it ends, regenerates code for the `MODEL` and `SIMULATION` of your environment (the Makefile defaults if unset); run the first command again before you run `./mimic`. If `check-format` fails, `./scripts/beautify.sh` formats the files.

**Keep a reference run** before you change anything, so that you can show afterwards what did not change:

```bash
if [ -e output/reference ]; then
  echo "output/reference exists and is kept as it is: move it away to take a new reference"
else
  make MODEL=sham SIMULATION=micro-uchuu-ascii-horizontal &&
    mkdir -p output && new=$(mktemp -d output/reference-new.XXXXXX) &&
    ./mimic models/sham/input/sham_micro-uchuu-ascii-horizontal.yaml > "$new/stars.log" &&
    ./mimic models/sham/input/sham_micro-uchuu-ascii-horizontal-black-holes.yaml &&
    cp -r output/sham-micro-uchuu-ascii-horizontal "$new/stars" &&
    cp -r output/sham-micro-uchuu-ascii-horizontal-black-holes "$new/both" &&
    mv "$new" output/reference
fi
```

One reference serves all the recipes. It appears only when every step succeeded. It has to be taken from the unchanged package; to take a new one, first move the old `output/reference` away.

**Comparing two outputs.** This script checks that every column of the first output is in the second with the same bytes. Extra columns in the second are allowed.

```bash
cat > output/compare_outputs.py <<'EOF'
import sys
sys.path.insert(0, "plot/mimic-plot")
from hdf5_reader import read_hdf5_snapshot
for snapshot in range(6):
    old, new = (read_hdf5_snapshot(path, snapshot) for path in sys.argv[1:3])
    assert len(old) == len(new), f"snapshot {snapshot}: {len(old)} rows before, {len(new)} now"
    for name in old.dtype.names:
        assert old[name].tobytes() == new[name].tobytes(), f"snapshot {snapshot}: {name} differs"
print("every column of the first output is unchanged in the second")
EOF
python3 output/compare_outputs.py output/reference/stars/sham.hdf5 \
  output/sham-micro-uchuu-ascii-horizontal/sham.hdf5
```

`read_hdf5_snapshot(path, snapshot)` returns the rows of one snapshot as a NumPy record array, one field per output property.

### The Engine's Boundaries

Matching a snapshot is four separate steps, each a function in `shared/` that can be called alone:

| Step | Function | What it decides |
|---|---|---|
| Select the population | `sham_select_catalogue()` (`sham_population.c`) | Which rows are matched |
| Rank a subset | `sham_rank_rows()` (`sham_ranking.c`) | Their order by a rank property |
| Couple the ranks | `sham_couple_ranks()` (`sham_ranking.c`) | A second order correlated with the first, if the quantity has one |
| Assign from a target | `sham_assign_masses()` (`sham_assignment.c`) | A mass and a status for every row |

`sham_matching.c` calls them in this order. **Every MPI task calls each enabled step, even with no local rows**: the steps contain collectives, so a task that skipped one would hang the others. Code you add to a step, or between two steps, must not return early on a local condition; see `shared/sham_population.h` for the contract.

A **rank property** is one row of the table in `shared/sham_rank_property.c`. One with a parameter is also known by name to `shared/sham_matching.c`, which checks that parameter and logs the exponent or epoch. A **matched quantity** is a thin module that owns what is its own: its names, output properties, units, status, random streams and parameters. Everything else it gets from `shared/sham_matching.c`.

### A Module or a Copy

Add an optional module to this package when the **core set** stays as it is: the history module `sham_halo_history` and one survival module. A new matched quantity, rank property or target is of this kind. A new survival module that sits beside `sham_retire_orphans` as a further choice in a run file is also supported (recipe 3). Copy the package (recipe 4) when your project changes the core set: it measures different histories, or your own survival rule takes the place of the package's.

### Combining Recipes

To copy and extend, do recipe 4 first, with its checks, then recipes 1 to 3 in the copy. There every path under `models/sham/`, the short paths of [Before You Start](#before-you-start) included, is the copy's, its run files are named `sham_mine_*.yaml`, and `MODEL=` and the fuzzer's `--model` take the copy's name: with the original's, the fuzzer tests the original and may still print `0 failed`. Of the standard commands, `make tests-snapshot-global-sham` tests the original alone and says nothing about a copy; run the copy's tests by path, as recipe 4 gives. The gate (`tests/manual/run_snapshot_global_battery.py`, whose paths are the original's), the case counts, the repository's guides and skills and the distributed gate belong to the original, and a private copy leaves them alone; the patterns of `scripts/fuzz_pipeline.py` are shared.

### Recipe 1: Add a Rank Property

**Use it when** you want to order halos by something the package already measures, or can compute from a row, and keep the same targets and the same population.

The example is `vpeak_mpeak` **(made up)**: `ShamVpeak * ShamMpeak^gamma`, with `ShamMpeak` in `1e10 Msun/h` and a new exponent parameter `gamma`.

1. `shared/sham_rank_property.h`: add `double gamma; /**< vpeak_mpeak: the exponent */` to `struct ShamRankParameters`, add the name and its definition to the table in the header comment, and state below it when yours is resolved. Correct *The first four are resolved for every row* only if yours is another that always is; if it has a value for every candidate alone, say *every candidate*.
2. `shared/sham_rank_property.c`: add the property's functions, and one row to `sham_rank_properties[]` just above the closing row of `NULL`s.

```c
static double vpeak_mpeak(const struct SnapshotContext *ctx, const struct Halo *halo,
                          const struct ShamRankParameters *parameters) {
  (void)ctx;
  return (double)halo->galaxy->ShamVpeak * pow((double)halo->galaxy->ShamMpeak, parameters->gamma);
}

static bool vpeak_mpeak_resolved(const struct SnapshotContext *ctx, const struct Halo *halo,
                                 const struct ShamRankParameters *parameters) {
  (void)ctx;
  (void)parameters;
  return halo->galaxy->ShamMpeak > 0.0f;
}

static int identify_gamma(const struct SnapshotContext *ctx,
                          const struct ShamRankParameters *parameters, uint64_t *bits) {
  (void)ctx;
  if (parameters == NULL || !isfinite(parameters->gamma)) {
    ERROR_LOG("SHAM rank: vpeak_mpeak needs a finite exponent gamma");
    return -1;
  }
  *bits = sham_parameter_bits(parameters->gamma);
  return 0;
}
```

The row is `{"vpeak_mpeak", vpeak_mpeak, vpeak_mpeak_resolved, identify_gamma},`. The four entries mean:

- **Value**: called only for a resolved row. It must be finite, not negative and no larger than `FLT_MAX`: `sham_rank_rows()` (`shared/sham_ranking.c`) refuses any other, and rounds it to `float` before ranking, so values that are equal as floats are ties, ordered by the seeded hash below. Keep an exponent to a range that keeps the values inside this one; a large one overflows it.
- **Resolved**: says whether the row has a value. An unresolved row ranks after every resolved one and gets status -1, so it takes no mass from a resolved row. Use `NULL` if every candidate has a value: rows that are not candidates are never ranked. A candidate's `ShamVpeak` cannot be 0, since the floor, given or found, is at least 1 km/s.
- **Identity** (`identify`): checks the parameters and returns the bits that go, with the property's name and the seed, into the hash that orders rows with **equal values**. Uses with the same name and parameters order their ties alike, so two quantities can share an order; others order them independently. Use `NULL` if there is no parameter.
- **Name**: the word a run file gives.

A property that can be unresolved (it has a `resolved` function) can only be used by a coupled quantity with a correlation of 1.

3. A new parameter needs a place to be read, checked and passed on. A property without one skips this step.
    - `shared/sham_matching.h`: add `struct ShamOptionalDouble gamma; /**< XGamma */` to the module's own fields of `struct ShamMatchParameters`.
    - `shared/sham_matching.c`: add `#define GAMMA_PROPERTY "vpeak_mpeak"` beside `ALPHA_PROPERTY`; in `set_property()`, add `|| check_property_parameter(def, p->property, GAMMA_PROPERTY, "Gamma", &p->gamma) != 0` to the condition that returns -1, and set `matching->rank_parameters.gamma = p->gamma.value + 0.0;` where `p->gamma.given`.
    - Each matching module that may use the property (`modules/sham_match_stellar_mass/`, `modules/sham_match_black_hole_mass/`): in its `.c`, add `SHAM_OPTIONAL_LOAD_PARAM_DOUBLE("ShamStellarMassGamma", p->gamma);` (with its own prefix, as a literal, which `lint-parameters` looks for) and add the name to `dependencies.parameters` in its `module_info.yaml`.
    - The `SHAM setup` log line does not show the new parameter; the unit tests compare that line whole, so change it only with them.
4. Tests:
    - A property with `NULL` for *Resolved* also gets a case beside `mpeak` in the stellar module's unit test and beside `coupled mpeak` in `test_coupling_refusals` of the black hole module's.
    - `modules/sham_match_stellar_mass/_tests/test_unit_sham_match_stellar_mass.c` lists the names in the message `ShamStellarMassProperty = 'Vpeak' is not one of ...`; append the new name.
    - `modules/sham_match_stellar_mass/_tests/test_integration_sham_match_stellar_mass.py` calculates every property itself and runs each: add yours to `rank_value()` (`None` where unresolved), its parameter's bits to `tie_parameter()` and a run to `RUNS`, and correct the count of *eight rank properties* in the docstring of `test_every_row_follows_the_definitions()`.
    - `modules/_tests/test_unit_sham_ranking.c`: `test_property_table` asserts the number of rows of the table. Give `test_parameters` a `.gamma = 0.5`, and add an entry to `expectations[]` with the six values, ranks and resolved count, from the `haloes[]` above it (an unresolved value is `NAN`). Correct the comments that count: *Six of the properties tie two resolved ones, and four leave some unresolved* and *The table holds the eight properties*. Rows with equal values are ordered by a hash, so compute the ranks rather than guess them, with the hash of the stellar module's integration test:

```bash
PYTHONPATH=tests:models/sham/modules/sham_match_stellar_mass/_tests python3 - <<'EOF'
import numpy as np
import test_integration_sham_match_stellar_mass as t
ids = [101, 102, 103, 104, 105, 106]
vpeak, mpeak = [300, 300, 150, 200, 100, 90], [50, 80, 20, 20, 90, 0]
values = [v * m**0.5 if m > 0 else None for v, m in zip(vpeak, mpeak)]
bits = int(np.float64(0.5).view(np.uint64))  # of gamma; 0 for a property without a parameter
order = sorted(range(6), key=lambda i: (values[i] is None, -float(np.float32(values[i] or 0)),
                                        t.tie_hash(42, "vpeak_mpeak", bits, ids[i])))
print(values, [order.index(i) for i in range(6)])
EOF
```

5. Documents: the rank property table of `modules/sham_match_stellar_mass/README.md`, the parameter tables of that page and of `modules/sham_match_black_hole_mass/README.md`, the count of rank properties under [Candidates and Rank Property](#candidates-and-rank-property) and, if yours can be unresolved, the list of those under *The coupling* in the black hole module's page.

**Build, test and run.** Run the standard commands, then `make MODEL=sham SIMULATION=micro-uchuu-ascii-horizontal`. Copy `input/sham_micro-uchuu-ascii-horizontal.yaml` to `input/sham_micro-uchuu-ascii-horizontal-vpeak-mpeak.yaml` **(made up)**, set `output_directory: output/sham-vpeak-mpeak`, `ShamStellarMassProperty: vpeak_mpeak`, add `ShamStellarMassGamma: 0.1`, and run `./mimic` on it. Make a second copy, `input/sham_micro-uchuu-ascii-horizontal-vpeak-mpeak-b.yaml` **(made up)**, with `output_directory: output/sham-vpeak-mpeak-b` and `ShamStellarMassGamma: 0.3`, and run that too. Afterwards move both run files out of the package, or list them under [Package Contents](#package-contents).

**See that it is right.** The output does not hold the value of a rank property, so compute it from the output's columns and check the order. With no scatter, a row with a larger value, after rounding to `float`, has at least the mass of one with a smaller value; rows with equal values are tied and may take either order. The script takes the output and the exponent:

```bash
cat > output/check_vpeak_mpeak.py <<'EOF'
import sys
import numpy as np
sys.path.insert(0, "plot/mimic-plot")
from hdf5_reader import read_hdf5_snapshot

def follows(rows, key):
    """Whether no row has a smaller mass than a row with a smaller float32 key"""
    masses = rows["StellarMass"]
    order = np.lexsort((-masses, -key.astype(np.float32)))
    return bool(np.all(np.diff(masses[order]) <= 0))

gamma = float(sys.argv[2])
assigned = tied = 0
new = vpeak = mpeak = True
for snapshot in range(6):
    rows = read_hdf5_snapshot(sys.argv[1], snapshot)
    rows = rows[rows["StellarMassStatus"] == 1]
    assigned += len(rows)
    value = rows["ShamVpeak"].astype(float) * rows["ShamMpeak"].astype(float) ** gamma
    counts = np.unique(value.astype(np.float32), return_counts=True)[1]
    tied += int(counts[counts > 1].sum())
    new = new and follows(rows, value)
    vpeak = vpeak and follows(rows, rows["ShamVpeak"])
    mpeak = mpeak and follows(rows, rows["ShamMpeak"])
print(f"assigned {assigned}; masses follow the new value: {new}, ShamVpeak: {vpeak},"
      f" ShamMpeak: {mpeak}; rows sharing a value: {tied}")
assert assigned > 0, "no row was assigned a mass"
assert new, "the masses are not in the order of the new value"
assert not vpeak and not mpeak, "the order is one a component alone gives"
EOF
python3 output/check_vpeak_mpeak.py output/sham-vpeak-mpeak/sham.hdf5 0.1
python3 output/check_vpeak_mpeak.py output/sham-vpeak-mpeak-b/sham.hdf5 0.3
```

Both must pass. That shows that the property is ranked on, since neither component alone gives its order, and that the parameter reaches the ranking: the two exponents give different orders, and `python3 output/check_vpeak_mpeak.py output/sham-vpeak-mpeak-b/sham.hdf5 0.1` fails. A property that the table refuses fails at startup with the list of names. A property without a parameter has one run: take `gamma` out of the script, compute `value` from its columns, and compare those in place of `ShamVpeak` and `ShamMpeak`. The last assertion fails if one column alone gives the order, as can happen on so small a fixture, which then cannot tell your property from that column.

### Recipe 2: Add a Matched Quantity

**Use it when** you want a further mass with a target mass function of its own, on the same population.

The example is a gas mass: module `sham_match_gas_mass`, properties `GasMass` and `GasMassStatus`, parameters `ShamGasMass*` and `ShamGasTarget*` (all **made up**). Copy the black hole module, which has everything a matched quantity can have. A quantity that is not coupled to its rank property sets `.coupling_stream = NULL` and reads no `...RhoS`.

1. `shared/sham_random.h`: add two stream names, so that the new quantity's scatter and coupling are independent of every other quantity's. Do not reuse one.

```c
#define SHAM_STREAM_GAS_MASS_SCATTER "gas_mass.scatter"
#define SHAM_STREAM_GAS_MASS_COUPLING "gas_mass.coupling"
```

2. `model_properties.yaml`: add two properties. `init_value` is what a row holds in a run without the module: mass 0, status -3.

```yaml
  - name: GasMass
    type: float
    units: 1e10 Msun/h
    description: Gas mass
    output: true
    init_source: default
    init_value: 0.0
    output_source: galaxy_property
    range: [0.0, 100000.0]
    sentinels: [0.0]

  - name: GasMassStatus
    type: int
    units: dimensionless
    description: >-
      Outcome of the gas mass matching (1 = mass assigned, 0 = not in the catalogue, -1 = rank
      property unresolved, -2 = beyond the target mass function, -3 = not matched)
    output: true
    init_source: default
    init_value: -3  # SHAM_STATUS_NOT_MATCHED
    output_source: galaxy_property
    range: [-3, 1]
```

The target is in physical `Msun`; `sham_assign_masses()` converts an assigned mass `M` to `M h / 1e10`, so `store()` receives `1e10 Msun/h` and must not convert again.

3. The module. Copy the black hole module, renaming:

```bash
new=models/sham/modules/sham_match_gas_mass
old=models/sham/modules/sham_match_black_hole_mass
mkdir -p $new/_tests
rename() {
  sed -e 's/black_hole_mass/gas_mass/g' -e 's/BlackHoleMass/GasMass/g' \
      -e 's/ShamBlackHole/ShamGas/g' -e 's/BLACK_HOLE_MASS/GAS_MASS/g' \
      -e 's/BLACK_HOLE_TABLE/GAS_TABLE/g' -e 's/BLACK_HOLES/GAS/g' \
      -e 's/black_holes/gas/g' -e 's/BlackHole/Gas/g' -e 's/black holes/gas masses/g' \
      -e 's/black hole/gas/g' "$1" > "$2"
}
rename $old/sham_match_black_hole_mass.c $new/sham_match_gas_mass.c
rename $old/module_info.yaml $new/module_info.yaml
rename $old/_tests/test_unit_sham_match_black_hole_mass.c \
  $new/_tests/test_unit_sham_match_gas_mass.c
rename $old/_tests/test_integration_sham_match_black_hole_mass.py \
  $new/_tests/test_integration_sham_match_gas_mass.py
rename $old/README.md $new/README.md
```

The renaming misses words split over two lines and local names such as `holes`. After the edits below, `grep -rniE 'black|holes|pairs' $new` shows what is left: each line should be about the black hole module itself.

4. `sham_match_gas_mass.c`: delete what is the black hole mass's alone, which is the pairs line: `STELLAR_MASS_MODULE_NAME`, `stellar_mass_matched`, `log_pairs()`, and everything in `_process_snapshot()` after the call of `sham_matching_process()`, which it returns. Delete the `#include` lines that then have no use: `<inttypes.h>`, `<stdbool.h>`, `error.h`, `module_registry.h`, `snapshot_collectives.h` and `shared/sham_assignment.h`. Keep the `_init()`, `_process_snapshot()` and `_cleanup()` names, which the core finds by the module name, and the calls of `sham_check_matching_order()` and `sham_matching_init()`. The `struct ShamMatchDefinition` now names your module, `quantity=gas_mass` for the log, the parameter prefixes `ShamGasMass` and `ShamGasTarget`, the two streams and your `store()`. Correct the copied file's header comment, which still describes the deleted count and names only `sham_match_stellar_mass` as coming first.
5. `module_info.yaml`: remove `StellarMassStatus` from `dependencies.properties`, and check the description. Do not list the shared sources in `additional_files`: `sham_halo_history` lists them, and the unit-test runner would link them twice. Correct the renamed `README.md`, which is the module's contract. The pairs line's parts are the reason in rule 3 under *Ordering*, `StellarMassStatus` under what it reads, the `SHAM audit pairs` entry under *Log* and two mentions of the pairs count under *Notes*. Rule 3 must name both earlier modules. *for both modules* under *Parameters* is stale, here and in the black hole module's README.
6. The order rule. `shared/sham_pipeline.c`: append `"sham_match_gas_mass",` to `sham_matching_modules[]`. Its place there is its place in `modules.post_snapshot`: a run that lists more than one must list them in this order, and each at most once; a wrong order is refused saying that the one later in this array *must come after* the other. Correct the comments that count the modules, in `shared/sham_pipeline.h` (*Two matching modules*) and `shared/sham_matching.h` (*two modules refuse*), and rule 3 under *Ordering* in the READMEs of the other matching modules.
7. A run file. Copy `input/sham_micro-uchuu-ascii-horizontal-black-holes.yaml` to `input/sham_micro-uchuu-ascii-horizontal-gas.yaml` **(made up)**. Add `- sham_match_gas_mass: process_snapshot` as the third entry under `post_snapshot`, set `output_directory: output/sham-gas`, add the module's parameters under `modules.parameters`, and correct the comments, which describe two modules. This wiring test uses the stellar-only fixture's Baldry coefficients as a dummy gas target. Replace them for a physical run:

```yaml
    ShamGasMassProperty: vpeak
    ShamGasMassRhoS: 0.7
    ShamGasMassScatter: 0.3
    ShamGasTargetLogMstar: 10.66
    ShamGasTargetPhi1: 3.96e-3
    ShamGasTargetAlpha1: -0.35
    ShamGasTargetPhi2: 0.79e-3
    ShamGasTargetAlpha2: -1.47
    ShamGasTargetHubble: 0.7
    ShamGasTargetLogMassFloor: 8.0
    ShamGasTargetRedshiftMax: 0.2
```

The seed, the persistence switch and the floor are shared and are already there. The row of rank `r`, counted from 0, takes the mass above which a mass function holds the density `(r + 0.5) / volume` (`sham_rank_density()`, `shared/sham_mass_function.c`), in the volume of the box. That function is the target when the scatter is 0, and otherwise the deconvolved one (`sham_scatter_intrinsic()`), not the target itself. In the `SHAM audit` line, `beyond` counts the candidates whose rank asks for a density that the function does not reach above its mass floor: they get status -2 and no mass. With another target `assigned` can therefore be less than `candidates`, and it is zero if the function holds less than half an object in the box.

8. Tests. In the unit test:
    - delete `test_pairs()` and its `TEST_RUN` line;
    - in `test_no_allocation_growth`, delete `both`, the call `list_matching_modules(both)` and the sentence of its comment about pairs;
    - end the message of `test_matched_snapshot` at *and no other*;
    - to list it beside the black hole module, add cases to `test_order()`;
    - the ranks of `test_coupled_order` for a correlation of 0.6 come from the new stream. Compute them from the integration test's own `coupled_order()`, which is written from the definitions, and put them in place of the three rows of numbers for snapshots 5, 6 and 7:

```bash
PYTHONPATH=tests:models/sham/modules/sham_match_gas_mass/_tests python3 - <<'EOF'
import test_integration_sham_match_gas_mass as t
for snapshot in (5, 6, 7):
    final = t.coupled_order(list(range(16)), list(range(1, 17)), 0.6, 42, snapshot)
    print(snapshot, [final.index(row) for row in range(16)])
EOF
```

The integration test needs the pairs line taken out of its docstring's list of cases, out of the docstring and body of `test_log_lines()`: the `"SHAM audit pairs"` term of `per_snapshot`, the `pairs` dictionary, and the block under `if with_stars:` that counts `holes` and compares `block[-1]`, together with the two asserts on `pairs` at the end. In `test_each_module_leaves_the_other_alone()` delete the assertion that no pairs line is logged, which can no longer fail, and make the assignment above it `rows, _ = _run(name, kept)`. These tests run your module alone and beside the stellar one only. For a run beside the black hole module, name the modules in the `modules` argument of `_execute()`. Some assertions depend on the new streams' random draws (that the coupling changes the order of some rows in every coupled run, and that the order of the noise alone differs between two snapshots). On six rows a new stream can fail one by chance; change the seed in that run and say so in a comment.

9. The gate (original only). `tests/manual/run_snapshot_global_battery.py`: add the two tests to the `sham` group on `micro-uchuu-ascii-horizontal`, as the other modules have them:

```python
            Test(
                "sham_match_gas_mass unit tests",
                SHAM_MODULES / "sham_match_gas_mass/_tests/test_unit_sham_match_gas_mass.c",
            ),
            Test(
                "sham_match_gas_mass integration tests",
                SHAM_MODULES / "sham_match_gas_mass/_tests/test_integration_sham_match_gas_mass.py",
            ),
```

10. The fuzzer (a copy needs this too), `scripts/fuzz_pipeline.py`, names the modules in patterns that a search for the module names misses. In `_VALIDATION_PATTERN`, change `sham_match_(?:stellar|black_hole)_mass` to `sham_match_(?:stellar|black_hole|gas)_mass`, and `Required model parameter 'ShamBlackHole` to `Required model parameter 'Sham(?:BlackHole|Gas)`.
11. `modules/_tests/test_integration_sham_history_pipeline.py`: `test_unmatched_rows_say_so()` lists what a run without matching modules writes. Add `"GasMass": 0.0` and `"GasMassStatus": -3` to its `expected`, and name them in its docstring. It names properties, so search for those too: `git grep --untracked -n "BlackHoleMass" -- models/sham tests scripts` shows every place that names the black hole mass's, and each needs a decision for yours.
12. Every other list, count or sentence about the modules. On this page: the opening sentence, which says what the package assigns; *A run lists up to four modules* and the module table under it; the [Output Contract](#output-contract) table; under [Parameters](#parameters), the list and *which both matching modules read*; under [Package Contents](#package-contents), *the two matched quantities*, *the four modules* and the run files; the sentences under [Plots](#plots) that say which module each figure needs; and *the two matching modules* under [Build, Run, and Test](#build-run-and-test). For the original only: the case counts and *two matching modules* in `tests/README.md` and `.agents/skills/mimic-validation-and-qa/SKILL.md`, under `make tests-snapshot-global`, and the list of parameter prefixes in `.agents/skills/mimic-config-and-flags/SKILL.md`, change too. `git grep --untracked -n "sham_match_" -- docs/*.md .agents models/sham tests simulations` finds the rest: the Developer Guide and User Guide sentences that list the matching modules, the skills under `.agents/skills/` that do, the module list in the docstring of `tests/manual/run_snapshot_global_battery.py`. It misses `tests/manual/test_distributed_identity.py`, whose `SHAM_QUANTITIES` lists the quantities of the run file `simulations/mini-millennium-horizontal/_tests/input/forest_blocks_sham.yaml`. Add the module to both if the distributed gate should run it. Also correct *both statuses* in the comments of `input/sham_mini-millennium.yaml` and `input/sham_mini-millennium-horizontal.yaml`, *with both quantities* under [Scientific Status](#scientific-status), *both masses* under [Build, Run, and Test](#build-run-and-test), *both modules* in the black hole module's page, and the comments of `model_properties.yaml` and of the black hole run file. Neither `parameter_ranges.yaml`, which the calibration bench reads, nor a figure is needed for the module to run and be tested; [Plots](#plots) describes how a figure is made.

**Build, test and run.** Run the standard commands, then `make MODEL=sham SIMULATION=micro-uchuu-ascii-horizontal`, `./mimic models/sham/input/sham_micro-uchuu-ascii-horizontal-gas.yaml`, and `python3 scripts/fuzz_pipeline.py --model sham --simulation micro-uchuu-ascii-horizontal --runs 300`, which must end with `0 failed`.

That random run may miss your module, so check step 10's patterns directly. This script runs your run file twice, once without `ShamGasMassProperty` and once with a correlation that the module refuses (`sham_match_gas_mass: ShamGasMassRhoS = 2 must be from -1 to 1`), and requires the fuzzer to classify each as `VALIDATION`, a deliberate refusal:

```bash
python3 - <<'EOF'
import sys
import tempfile
import yaml

sys.path.insert(0, "scripts")
import fuzz_pipeline as fuzz

run_file = "models/sham/input/sham_micro-uchuu-ascii-horizontal-gas.yaml"
with tempfile.TemporaryDirectory() as output:
    for name, value in (("ShamGasMassProperty", None), ("ShamGasMassRhoS", 2)):
        with open(run_file) as handle:
            config = yaml.safe_load(handle)
        config["output"]["output_directory"] = output
        if value is None:
            del config["modules"]["parameters"][name]
        else:
            config["modules"]["parameters"][name] = value
        result = fuzz.run_mimic_dropping_unread(config, 120)
        status, reason = fuzz.classify(*result, strict=False)
        print(status, reason)
        assert status == "VALIDATION", f"{name}: {status} {reason}"
EOF
```

It fails with either of the two changes of step 10 left out.

**See that it is right.** The log holds `SHAM audit quantity=gas_mass` lines with `assigned` above zero from snapshot 1. The integration test compares every row's status and mass with a calculation from the definitions. To show that other results are unchanged, compare the two-quantity reference with the new run, `python3 output/compare_outputs.py output/reference/both/sham.hdf5 output/sham-gas/sham.hdf5`: every old column must be unchanged.

### Recipe 3: Change the Population

**Use it when** a row whose subhalo is lost should stay in the run, or be handled otherwise than by dropping it.

Two places decide two different things, and a change to one does nothing to the other:

- The **survival module** decides which rows **stay in the run**. The core hands a lost galaxy on as a `Type` 2 row; `sham_retire_orphans` turns it into `Type` 3, so that it is neither written nor inherited.
- `shared/sham_population.c` decides which rows are **matched**: the catalogue is `Type` 0 and 1 rows with `ShamVpeak` at or above the floor. A survival module that keeps `Type` 2 rows puts them in the output **unmatched** until this file admits them too.

The example is `sham_keep_orphans` **(made up)**, which keeps every lost row. It demonstrates the two places; it is not an orphan model (see [below](#two-extensions-that-are-not-built)). Do it in a [copy](#recipe-4-copy-the-package) if your rule replaces the package's; here it is added beside `sham_retire_orphans`.

**Step 1: the survival module.**

1. Make `modules/sham_keep_orphans/` with `sham_keep_orphans.c`, `module_info.yaml`, `README.md` and `_tests/test_unit_sham_keep_orphans.c`. Start from the files of `modules/sham_retire_orphans/`. The `.c` has `sham_keep_orphans_init()`, `_process()` and `_cleanup()`. `_init()` calls `sham_check_pipeline_order(sham_survival_modules)` first and refuses a run without `MimicConfig.SeedAllSubhalos`, as the present module does, naming itself in the message. `_process()` keeps the present module's refusal of an empty workspace and changes no row. Correct what the copied file still says of the old rule: its header comment (the `@file` block), and the startup message `SHAM orphan retirement initialized: no lost subhalo is kept`, which becomes `SHAM orphan keeping initialized: every lost subhalo is kept`. In `module_info.yaml` change the name, description and test path; keep `supported_processing_modes: [process_full_halo]` and do not list the shared sources.
2. `shared/sham_pipeline.c`: append `"sham_keep_orphans",` to `sham_survival_modules[]`. The order rule is then: `sham_halo_history` once in `modules.pre_timestep`, and after it **exactly one** survival module in the same phase. A run lists the new module in place of the old one; earlier than the history module it would change the rows that show each merger.
3. The unit test: change the three `extern` names, the module name in the expected message, and `after[]` in `test_only_type_2_rows_change` (and its name and comment) so that no row changes. `test_init_needs_seeding` calls `sham_list_history_pipeline()` (`modules/_tests/sham_test_fixtures.h`), which lists `sham_retire_orphans`, so it would test your `init()` in a pipeline that does not hold it. Leave that shared fixture alone: add this to your test file, and call it in place of `sham_list_history_pipeline()`.

```c
static void list_keep_pipeline(void) {
  static struct PhaseModuleConfig pipeline[] = {
      {.module_name = "sham_halo_history", .processing_mode = PROCESSING_MODE_FULL_HALO},
      {.module_name = "sham_keep_orphans", .processing_mode = PROCESSING_MODE_FULL_HALO},
  };
  MimicConfig.pre_timestep = pipeline;
  MimicConfig.num_pre_timestep = 2;
}
```

4. `tests/manual/run_snapshot_global_battery.py` (original only): add the unit test to the `sham` group, beside the `sham_retire_orphans` entry:

```python
            Test(
                "sham_keep_orphans unit tests",
                SHAM_MODULES / "sham_keep_orphans/_tests/test_unit_sham_keep_orphans.c",
            ),
```

5. `scripts/fuzz_pipeline.py` (a copy needs this too) names the survival module in two places. In `_VALIDATION_PATTERN`, change `sham_(?:halo_history|retire_orphans) needs` to `sham_(?:halo_history|retire_orphans|keep_orphans) needs`, so that its refusal counts as deliberate. In `_close_sham_dependencies()`, add `"sham_keep_orphans"` to the tuple `("sham_halo_history", "sham_retire_orphans")`: the fuzzer adds only the names that the model's canonical run file, `input/sham_micro-uchuu-ascii-horizontal.yaml`, lists, so each package gets its own survival module.
6. A run file: copy `input/sham_micro-uchuu-ascii-horizontal.yaml` to `input/sham_micro-uchuu-ascii-horizontal-keep.yaml` **(made up)**, set `output_directory: output/sham-keep` and replace `sham_retire_orphans` with `sham_keep_orphans`.

7. The most modules that a run lists does not change, since it has exactly one survival module: at the top of this page, say that `sham_keep_orphans` is an alternative to `sham_retire_orphans`, and add its row to the module table as such. *The first two run together or not at all*, below that table, is now the history module and one survival module; under [Parameters](#parameters) the new module, like `sham_retire_orphans`, takes none. The package gains a module, so add one to the count under [Package Contents](#package-contents). For the original only, the new unit test also changes the case count of `make tests-snapshot-global` in `tests/README.md` and `.agents/skills/mimic-validation-and-qa/SKILL.md`.

Run the standard commands, rebuild, run `./mimic models/sham/input/sham_micro-uchuu-ascii-horizontal-keep.yaml > output/sham-keep.log`, and look at the rows and the candidates:

```bash
grep -o "SHAM floor.*" output/reference/stars.log output/sham-keep.log
python3 - output/reference/stars/sham.hdf5 output/sham-keep/sham.hdf5 <<'EOF'
import sys
sys.path.insert(0, "plot/mimic-plot")
from hdf5_reader import read_hdf5_snapshot
for snapshot in range(6):
    old, new = (read_hdf5_snapshot(path, snapshot) for path in sys.argv[1:3])
    print(snapshot, "rows", len(old), "->", len(new), "Type 2:", int((new["Type"] == 2).sum()),
          "assigned", int((old["StellarMassStatus"] == 1).sum()), "->",
          int((new["StellarMassStatus"] == 1).sum()))
EOF
```

The output now has more rows, among them `Type` 2 rows, and the `rows=` and `candidates=` numbers of the `SHAM floor` lines are the same in the two logs: the lost rows are in the output and not in the population (their `StellarMassStatus` is 0 and `ShamGhost` 1).

**Step 2: the candidates.** Admit the kept rows to the matching.

1. `shared/sham_population.c`: `is_halo_row()` decides both which rows are counted and which enter the catalogue. Make it return true for `Type` 2 as well, and correct its comment and the definition of the catalogue in `sham_population.h`.
2. `modules/_tests/test_unit_sham_population.c`: `test_catalogue_rows` pins that a `Type` 2 row is not counted. Make its last row (`Type` 2 with a negative velocity, which is now checked and refused) `Type` 3, expect three catalogue rows (indices 0, 2 and 3) and `num_rows` 5, and correct the comments and the message. `modules/_tests/test_unit_sham_assignment.c` has one more: in `test_masses_without_scatter`, the row commented `a lost subhalo` is `Type` 2; make it `Type` 3.
3. A galaxy kept after its subhalo is lost still carries the history it had: `sham_halo_history` does not update a `Type` 2 row, its `Vmax` and position are those last measured and its `Mvir` is zero. Choose the rank property with this in mind, and document it in the module's README.

Run the standard commands, rebuild and run the same run file again, and repeat the check. The `rows=` and `candidates=` numbers of the `SHAM floor` lines are now higher than in the reference log at the snapshots that have `Type` 2 rows, and `assigned` with them. Correct the statements elsewhere that no longer hold: on this page, *Halos of the catalogue only* under [Scientific Status](#scientific-status), the definition of a candidate under [Candidates and Rank Property](#candidates-and-rank-property), and two figures under [Plots](#plots) (`sham_stellar_halo_relation` draws a `Type` 2 row neither as a central nor as a satellite, and `sham_satellite_fraction` counts `Type` 1 alone as satellites); and every `Type` 0 or 1 in the comments of `shared/sham_population.c` and `shared/sham_population.h`.

### Recipe 4: Copy the Package

**Use it when** your project changes the core set, or wants targets, run files and code that change independently of this package. One build holds one package, so the copy cannot disturb the original.

The new package is `sham_mine` **(made up)**.

```bash
rsync -a --exclude __pycache__ models/sham/ models/sham_mine/
for f in models/sham_mine/input/sham_*.yaml; do
  sed -e 's/^  name: sham$/  name: sham_mine/' -e 's#output/sham-#output/sham_mine-#' \
      -e 's#models/sham/#models/sham_mine/#' "$f" > "${f/input\/sham_/input/sham_mine_}"
  mv "$f" "$f.orig"
done
mkdir -p models/sham_mine/input/original && mv models/sham_mine/input/*.orig models/sham_mine/input/original/
```

**Must change:** the package directory; `model.name` in every run file (Mimic refuses a run file whose name is not the compiled model); the run files' names, to `<model>_<simulation>.yaml`, which the tests and the fuzzer look for; output directories, so that the two packages do not overwrite each other; the path of any table a run file reads from inside the package; and the package name inside the copy's tests. `models/sham_mine/input/original/` holds the untouched copies of the run files; delete it, or keep it out of your commit.

**May stay:** module names, property names and parameter names (`sham_*`, `Sham*`), because only one package is compiled at a time; the `output_filename`.

In the copy's tests, change the package name:

```bash
for f in models/sham_mine/modules/_tests/test_integration_*.py \
         models/sham_mine/modules/*/_tests/test_integration_*.py; do
  sed -e 's/compiled_model() != "sham"/compiled_model() != "sham_mine"/' \
      -e 's/not sham"/not sham_mine"/' -e 's#models/sham/#models/sham_mine/#' \
      -e 's#"models" / "sham" /#"models" / "sham_mine" /#' \
      -e 's/f"sham_{PACKAGE_SIMULATION}/f"sham_mine_{PACKAGE_SIMULATION}/' "$f" > "$f.new"
  mv "$f.new" "$f"
done
```

**Outside the copy**, these refer to `sham` by name, and a private copy needs no change to them: the targets `tests-snapshot-global-sham` and the `sham` groups of `tests/manual/run_snapshot_global_battery.py`; `tests/manual/test_distributed_identity.py` and its run file; the calibration specs and tests under `bench/mimic-bench/`; the plot tests under `plot/mimic-plot/tests/`; the documents and continuous integration. `scripts/fuzz_pipeline.py` is shared: change it when the copy has a module or a parameter prefix that the original has not (recipe 2, step 10; recipe 3, Step 1, item 5), and when you sample pipelines for the copy with `--sampling valid-subset`, whose `model == "sham"` branch closes them for `sham` alone: add your name there.

**Inside the copy**, the comments of the run files and of the black hole table, `modules/_tests/sham_test_fixtures.h`, `modules/_tests/module_info.yaml`, `parameter_ranges.yaml`, `plots/figures/__init__.py` and the module READMEs (which give `make tests-snapshot-global-sham`) still name the original. These find them:

```bash
grep -rnw sham models/sham_mine --exclude='*.c' --exclude-dir=original
grep -rnE 'sham_(micro|mini)|snapshot-global-sham|models/sham/' models/sham_mine --exclude-dir=original
```

**The copy's `README.md`** describes your package. Change its names and paths, replace *Adapting This Package* with a link to `../sham/README.md#adapting-this-package`, and remove *Real-Box Measurements*, *Follow-ups* and the links to them, which are about the original. `make tests-snapshot-global-sham` does not test a copy: replace it, and what is said of it, with the commands below, and point the module READMEs there. Point the link in `modules/sham_retire_orphans/README.md` to `../../../sham/README.md#recipe-3-change-the-population`.

**Build and test the copy.** The package's gate does not run a copy's tests, so run them by path:

```bash
export MODEL=sham_mine SIMULATION=micro-uchuu-ascii-horizontal
make generate validate-modules lint-parameters check-generated
make TEST_BUILD=yes
bash -ec 'for t in models/sham_mine/modules/_tests/test_unit_*.c \
  models/sham_mine/modules/*/_tests/test_unit_*.c; do tests/unit/run_tests.sh "$t"; done'
bash -ec 'for t in models/sham_mine/modules/*/_tests/test_integration_*.py; do python3 "$t"; done'
export SIMULATION=mini-millennium-horizontal
make TEST_BUILD=yes
python3 models/sham_mine/modules/_tests/test_integration_sham_history_pipeline.py
unset MODEL SIMULATION
make check-docs check-format
```

**Run it and see that the original is untouched.** Both packages must still build, the original's output must be unchanged, and nothing outside the new directory may differ:

```bash
make MODEL=sham_mine SIMULATION=micro-uchuu-ascii-horizontal
./mimic models/sham_mine/input/sham_mine_micro-uchuu-ascii-horizontal.yaml
make clean   # or make may keep the copy's objects
make MODEL=sham SIMULATION=micro-uchuu-ascii-horizontal
./mimic models/sham/input/sham_micro-uchuu-ascii-horizontal.yaml
python3 scripts/compare_cross_format_identity.py output/reference/stars/sham \
  output/sham-micro-uchuu-ascii-horizontal/sham
git status --porcelain --untracked-files=all | grep -v ' models/sham_mine/' || true
find models/sham_mine -name __pycache__
```

The comparison must pass, and the last two commands must print nothing, except a `scripts/fuzz_pipeline.py` line if you changed it for the copy. The copy's own output has every column of the reference, also after it has gained properties: `python3 output/compare_outputs.py output/reference/stars/sham.hdf5 output/sham_mine-micro-uchuu-ascii-horizontal/sham.hdf5`.

### What the Tests and the Gate Do Not Cover

A new module is covered only where you add it. `make tests-snapshot-global-sham` runs the test files it lists by path, so an unlisted test never runs; the `tests`, `tests-unit` and `tests-integration` targets do not register the model tests of horizontal packages. The distributed identity gate (`make tests-distributed`, which needs MPI) runs the modules listed in `forest_blocks_sham.yaml`, and the fuzzer samples the modules it discovers but checks only that a run does not fail, not that it is right. Nothing here validates a result against observations.

### Two Extensions That Are Not Built

**An orphan model** replaces the survival module and changes which rows are candidates (recipe 3). Beyond that code it has to own the rows it keeps: how long they survive; their positions and velocities, which the core leaves where the subhalo was last seen; changes of host; and the value of their rank property. It also needs its satellite fractions and its small-scale clustering validated against observations or a higher-resolution run, at more than one resolution, because the orphans it keeps stand in for what the resolution lost.

**Conditional matching** assigns a second property at fixed mass, such as colour or star formation rate. It runs after a first matcher, reuses the ranking within bins of the first mass, and needs a conditional target (the distribution of the second property at given mass) and its own validation.

## Real-Box Measurements

Measured on 2026-12-25 on macOS (arm64), single process.

### micro-Uchuu

The shipped `input/sham_micro-uchuu-horizontal.yaml` on the 100 Mpc/h box (`h = 0.6774`, `3.2171e6 Mpc^3`) took 7 to 9 s and 2.4 to 2.6 GB at peak over two runs. Snapshot 49 has 561,266 rows: 486,249 are not candidates (status 0) and 75,017 are (`ShamVpeak >= 80 km/s`), all assigned, none unresolved or beyond the target. Masses run from `log10 M* = 8.27` to 11.65, in physical `Msun`. Against the Baldry target integrated over each 0.25 dex bin and this volume:

| `log10 M*` [Msun] | Counted | Expected |
|---|---|---|
| 8.25–8.50 | 15,265 | 16,391.1 |
| 8.50–8.75 | 12,602 | 12,602.0 |
| 8.75–9.00 | 9,758 | 9,757.4 |
| 9.00–9.25 | 7,653 | 7,653.3 |
| 9.25–9.50 | 6,139 | 6,139.1 |
| 9.50–9.75 | 5,101 | 5,101.0 |
| 9.75–10.00 | 4,440 | 4,440.1 |
| 10.00–10.25 | 4,036 | 4,035.4 |
| 10.25–10.50 | 3,692 | 3,692.9 |
| 10.50–10.75 | 3,125 | 3,124.9 |
| 10.75–11.00 | 2,113 | 2,112.3 |
| 11.00–11.25 | 908 | 908.6 |
| 11.25–11.50 | 176 | 175.8 |
| 11.50–11.75 | 9 | 8.9 |

Every bin lying wholly inside the assigned range is within one galaxy. The first is partly filled: candidates run out at 8.27.

### Two Whole Boxes With Scatter

These settings are not those of a shipped run file. Against `sham_micro-uchuu-horizontal.yaml` they use Millennium (500 Mpc/h, `h = 0.73`, output snapshot 61) or mini-Uchuu (400 Mpc/h, `h = 0.6774`, snapshot 47), not snapshot 49; `ShamHistoryMinParticles` 50, not 100; no `ShamMinVpeak`, but a floor found by the run with `ShamCompletenessFraction` 0.9 and `ShamMinParticles` 50; `ShamSeed` 601, not 42; `ShamStellarMassScatter` 0.15 dex, not 0; and `ShamTargetLogMassFloor` 7, not 8. The times are upper estimates, as the two runs shared a machine.

Millennium took 3 min 10 s and 88.5 GB for 17,913,580 rows; its floor was `ShamVpeak` 87.1 km/s, and all 6,059,495 rows above it got a mass. mini-Uchuu took 5 min 52 s and 96.6 GB for 33,835,576 rows; its floor was 66.1 km/s, and all 8,578,555 rows above it got a mass.

For the rarest galaxies, with masses now in `h^-2 Msun`: from `10^9.4` to `10^11.4`, in bins 0.4 dex wide up to `10^11` and 0.2 dex above, every count is within 1.8 times the square root of its expectation. Above `10^11.4`, Millennium holds 16 where the target gives 8.2, 2.7 times the counting noise. mini-Uchuu holds 6 where it gives 4.2, a difference smaller than the square root of the expectation. Residual deconvolution error is one possible explanation for the excess.

### Beside Observations

The two runs with scatter, `z ≈ 0.04`: `log10[M*/(h^-2 Msun)] = log10(StellarMass × 10^10 × h)`. Satellite-fraction differences are absolute, clustering differences relative to observation. Never tuned; no pass mark.

Against Zu & Mandelbaum (2015), Millennium's Type 1 satellite fraction is 0.05–0.10 low at 9.4–10.6, 0–0.06 high above; mini-Uchuu's is 0.05–0.17 low at 8.5–11.2, 0.01 high at 11.2–11.4, 0.05 low above (six galaxies). Millennium's catalogue misses part of the target at 8.5–9.4, so that bin is omitted. Against fractions derived from Yang et al.'s (2012) mass functions (edges lowered to Chabrier, most massive member central), Millennium is 0.07–0.13 low at 9–10, 0–0.05 high at 10–11, 0.02 low at 11–11.5; mini-Uchuu 0.04–0.15 low.

Projected correlation function `wp(rp)` and projected separation `rp`, both Mpc/h, against Hearin et al. (2014): above the 10.6 mass threshold both runs are about 5–60% high at every measured separation. Above 9.8 and 10.2, Millennium is within about 10% below 0.4, then up to ~40% high; mini-Uchuu 10–20% low below 1.2, within about 10% to 7, then 5–35% high. Farrow et al. (2015): at 9.5–10.5 both are low inside 0.3 (20–70%) and beyond 4 (15–40%). Between, mini-Uchuu is 5–35% low; Millennium 24% low to 2% high at 9.5–10 but at 10–10.5 up to 21% high at 0.5–2.9. At 10.5–11, Millennium is up to 55% high at 0.15–2.5, mini-Uchuu within 20% below 4; both 10–40% low beyond 4.

mini-Uchuu's Type 1 satellite fraction is 0.05–0.10 below Millennium's (9.4–11.4), threshold clustering up to 30% weaker.

Missing orphans (lost subhaloes whose galaxies would survive) are a possible, untested cause of what is low: lower-mass satellites, small scales. Mass estimators, redshift and satellite definitions differ.

## Follow-ups

- **Orphans.** The orphan model is not built: see [Two Extensions That Are Not Built](#two-extensions-that-are-not-built).

## References

- Conroy, Wechsler & Kravtsov (2006), ApJ 647, 201: subhalo abundance matching and the ranking construction
- Vale & Ostriker (2006), MNRAS 371, 1173: matching luminosity functions to (sub)halo mass functions
- Behroozi, Conroy & Wechsler (2010), ApJ 717, 379: abundance matching and its uncertainties, including scatter
- Reddick et al. (2013), ApJ 771, 30: peak circular velocity as the ranking proxy and the role of scatter
- Baldry et al. (2012), MNRAS 421, 621: the GAMA `z < 0.06` double Schechter stellar mass function used as the target
- Yang et al. (2012), ApJ 752, 41: group catalogue mass functions, from which a satellite fraction is derived
- Hearin et al. (2014), MNRAS 444, 729: projected clustering above stellar mass thresholds
- Farrow et al. (2015), MNRAS 454, 2120: projected clustering in stellar mass bins
- Zu & Mandelbaum (2015), MNRAS 454, 1161: satellite fraction by stellar mass
