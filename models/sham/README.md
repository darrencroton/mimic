# SHAM Model Package

This package assigns stellar masses, black hole masses or both to halo catalogues by subhalo abundance matching (SHAM): it orders the halos and subhalos of a snapshot by a halo property and hands out masses drawn from a target mass function, the larger masses to the larger values of the property. Scatter in mass, or a black hole mass coupled less than fully to the property, loosens that order; a coupling of -1 reverses it, before any scatter in the mass is added. There is no star formation, gas or merger physics.

A run lists these modules, in this order:

| Module | Phase | Job |
|---|---|---|
| [`sham_halo_history`](modules/sham_halo_history/README.md) | `pre_timestep` | Measures the history of every branch: peak velocity and mass, the peak mass at every snapshot, resolution, mergers |
| [`sham_retire_orphans`](modules/sham_retire_orphans/README.md) | `pre_timestep` | Survival module: drops every galaxy whose subhalo is lost |
| [`sham_match_stellar_mass`](modules/sham_match_stellar_mass/README.md) | `post_snapshot` | Gives the rows of each output snapshot a stellar mass |
| [`sham_match_black_hole_mass`](modules/sham_match_black_hole_mass/README.md) | `post_snapshot` | Gives them a black hole mass, in an order that may be correlated with the property instead of equal to it |

The first two run together or not at all, under either driver, and need `model.seed_all_subhalos: true`. Each matching module is optional and needs both of them. Matching needs the whole snapshot at once, so it runs only under the horizontal driver. Startup refuses any other order. See the [Developer Guide](../../docs/DEVELOPER-GUIDE.md#creating-physics-modules) for the model-package pattern and the [sage16 package](../sage16/README.md) for a physics model at production scale.

## Scientific Status

- **Targets.** The shipped runs that match stellar masses alone use one published function, measured at low redshift; the example with both quantities uses made-up targets. A Schechter target applies only to output snapshots inside a declared redshift window (`ShamTargetRedshiftMax`); startup fails if any output snapshot lies outside it. A target may instead be a table with a mass function at one or more redshifts.
- **Scatter.** Each quantity can scatter in log mass at a fixed rank. The target is deconvolved first and the scattered masses are then corrected, so that they still follow it. The shipped runs that match stellar masses alone have zero scatter; the example with both quantities scatters each of them.
- **Halos of the catalogue only.** The rows matched are Type 0 (FoF central) and Type 1 (resolved subhalo). With `model.seed_all_subhalos: true` core creates a galaxy on every halo that inherits none, so every halo of the catalogue has a row. A galaxy leaves the run when its subhalo is lost.
- **No observational parity claim.** The matched rows reproduce their target by construction, within three limits. The halos of the box are a finite sample of it. It holds only inside the target's range of mass, so candidates too many for the target (with scatter, for the deconvolved one) get no mass (status -2). With scatter, a mass that lands below the target's lowest or above its highest mass is kept as it is, without correction, so a target should reach up to masses where it holds no object in the box. Where the resolved candidates run out before the target does, the ranks below them have no row, so the target is not followed below the mass at which they run out; with scatter, the masses those ranks would have given are missing above that point too. In the `SHAM audit` line, `leakage_log_mass` gives the lowest `log10 M [Msun]` above which missing ranks contribute less than 5% of the fully reconvolved density in every bin. Scatter is not a fourth limit: no deconvolution is exact where the target falls faster than a Gaussian spread can follow, but the masses are then corrected to the target (`shared/sham_scatter.h`). The price is a scatter that differs from the width asked for where the correction is large. A large `reconvolution_dex` is a sign of it: it gives the largest absolute logarithmic error of the reconvolved function, before the correction, in bins centred more than two scatter widths from both ends of the range and above whose lower edge the target predicts at least one object in the box. It is `unavailable` at zero scatter or when no bin qualifies, and it excludes the effect of missing ranks. Nothing here claims that the resulting clustering, satellite fractions or stellar-to-halo relation match observations. The fixture run files use a small synthetic population that is not a complete cosmological volume; what the package does on real boxes is under [Real-Box Measurements](#real-box-measurements).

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

Units at the boundary: the simulation's `BoxSize` is comoving `Mpc/h`, so the comoving density of zero-based rank `r` is `n_r = (r + 0.5) / BoxSize^3 * h_sim^3` in `Mpc^-3` at the simulation's `h`; the rank's mass `M*` is the one with `n(>M*) = n_r`. At zero scatter `n` is the target above and `M*` is the assigned mass. With a scatter of `sigma` dex, `n` belongs to the deconvolved target instead, and the assigned mass is `log10 M* + sigma g`, with `g` the row's Gaussian deviate, corrected within the target's range so that the masses follow the target (`shared/sham_scatter.h`). The assigned mass is physical `Msun`, stored as `StellarMass = M h_sim / 1e10` in Mimic's internal `1e10 Msun/h`.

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

`sham_halo_history` writes `ShamVpeak`, `ShamMpeak`, the peak mass as it stood at every snapshot (`ShamMpeakHistory`), the first resolved snapshot, the velocities at the mass peak, whether the branch was ever a satellite, and the sum of the smaller of the two peak masses in each major merger. Its README defines every property and merger rule, and how to read early mass, the epoch of the peak and formation redshift from the history. [`ADAPTING.md`](ADAPTING.md#recipe-3-change-the-population) says how to add another survival module; a run with `sham_halo_history` needs exactly one.

`input/sham_mini-millennium.yaml` and `input/sham_mini-millennium-horizontal.yaml` run this pair alone. Neither run assigns stellar or black hole masses: both are 0, both mass statuses are -3 and every `ShamGhost` is 1.

What the catalogue's halo mass and `Len` are, and how its main branch was chosen, differs between simulations: see the section on them in each `simulations/<name>/README.md`.

## Parameters

Each module's README defines the parameters it reads:

- [`sham_halo_history`](modules/sham_halo_history/README.md#parameters): `ShamHistoryMinParticles`, `ShamMajorMergerRatio`. `sham_retire_orphans` takes none.
- [`sham_match_stellar_mass`](modules/sham_match_stellar_mass/README.md#parameters): the seed, the floor and the persistence of the scatter, which both matching modules read; and `ShamStellarMass*` and `ShamTarget*`, its own rank property, scatter and target.
- [`sham_match_black_hole_mass`](modules/sham_match_black_hole_mass/README.md#parameters): `ShamBlackHoleMass*` and `ShamBlackHoleTarget*`.

No parameter is converted through `parameter_units.yaml`; the package has none.

## Package Contents

- `model_properties.yaml`: the masses and statuses of the matched quantities, `ShamGhost`, and the ten branch-history properties.
- `input/sham_micro-uchuu-ascii-horizontal.yaml`: the fixture run file of the stellar masses (Baldry et al. 2012 target, `ShamTargetLogMassFloor 8.0`, `ShamMinVpeak 80`, and a widened `ShamTargetRedshiftMax 0.2` so every fixture snapshot, `z = 0.1943` to `0.0005`, is matched).
- `input/sham_micro-uchuu-ascii-horizontal-black-holes.yaml`: the fixture with both matching modules, scatter in each and a correlation of 0.7, on made-up targets: a Schechter function for the stellar masses and `input/made_up_black_hole_mass_function.txt` for the black hole masses. It shows how such a run is written; its masses mean nothing.
- `input/sham_micro-uchuu-ascii-horizontal-realdata.yaml`: the real 100 Mpc/h micro-Uchuu box through `micro-uchuu-ascii-horizontal`'s own dataset (converted from Consistent-Trees ASCII, read through the package's `snapshots` link), with the module settings of `sham_micro-uchuu-horizontal.yaml`.
- `input/sham_micro-uchuu-horizontal.yaml`: the real 100 Mpc/h micro-Uchuu box (horizontal HDF5 version 3) with `snapshot_list: [49]` (`z = 0.0005`), `ShamTargetRedshiftMax 0.1` and `ShamMinVpeak 80`. Snapshot 49 has the lowest redshift and is closest to the GAMA sample. Snapshots 46 to 48 also satisfy the window and could be listed.
- `input/sham_mini-millennium.yaml` and `input/sham_mini-millennium-horizontal.yaml`: the histories alone on mini-Millennium, under the vertical and the horizontal driver, at eight output snapshots.
- `parameter_ranges.yaml`: the ranges the calibration bench reads.
- `modules/`: the modules, each with its README and tests.
- `shared/`: the method the modules call, each file's definitions in its header.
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

`make tests-snapshot-global-sham` builds the fixture pair as a test build and runs every unit test of the package and the integration tests of the matching modules, then builds `mini-millennium-horizontal` and runs the integration test of the history pipeline. It is the command that tests the package on a horizontal pair: `make tests` with such a `MODEL` and `SIMULATION` runs none of the package's tests. `make tests-snapshot-global` includes it. The integration tests run the executable on the committed fixtures and compare every row with values calculated from the definitions or, for the histories, worked out by hand; one uses the shipped fixture run file with only its output directory changed. The executable cases report NA (not applicable) under `MODEL=sham` with a simulation other than their fixture's.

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

Both mass function figures draw the target as the module builds it, per comoving `Mpc^3` and per dex at the simulation's `h`; with scatter the masses are meant to follow that function, not the deconvolved one. A double Schechter target is converted to the simulation's `h`, drawn from the quantity's `...TargetLogMassFloor` (the dotted line) to `120 M*`. A table target is drawn over its own masses, converted as its header declares, at the redshift the module reads it: the output's own for `...TargetRedshift: snapshot`, otherwise the fixed one. A table's path is taken from the directory the plotter is run in, so run it from the directory Mimic was started in; if the table cannot be read, or its name is a number that the run file does not quote, the legend says so and the figure has no target line, as it has none for a redshift outside the table. The shipped run with both kinds of target is the black hole fixture run:

```bash
mimic_venv/bin/python plot/mimic-plot/mimic-plot.py \
  --param-file models/sham/input/sham_micro-uchuu-ascii-horizontal-black-holes.yaml
```

The two figures share `plots/figures/matched_mass_function.py`, so a further matched quantity gets a figure of its own from a `MatchedQuantity` entry there, a module like `black_hole_mass_function.py`, and its registry and profile entries. The profiles are `plots/profiles/default.yaml` and `micro-uchuu-horizontal_plot_profile.yaml`.

## Adapting This Package

[`ADAPTING.md`](ADAPTING.md) is the developer guide: the engine's boundaries, four recipes (a rank property, a matched quantity, another survival rule, a copy of the package) and two extensions that are not built.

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

Millennium took about 3 min and 66 to 89 GB at peak over four runs for 17,913,580 rows; its floor was `ShamVpeak` 87.1 km/s, and all 6,059,495 rows above it got a mass. mini-Uchuu took 5 min 27 s to 5 min 52 s and 66 to 97 GB for 33,835,576 rows; its floor was 66.1 km/s, and all 8,578,555 rows above it got a mass.

The counts follow the target up to the rarest galaxies. With masses now in `h^-2 Msun`, from `10^9.4` to `10^12`, in bins 0.4 dex wide up to `10^11`, 0.2 dex above and one from `10^11.4`, every count is within 1.4 times the square root of its expectation. In that last bin Millennium holds 10 where the target gives 8.2, and mini-Uchuu 4 where it gives 4.2.

It is there that the masses need their correction: before it, the deconvolved target would give 12.6 and 6.4. `reconvolution_dex` is 0.25 and 0.20. The correction lowers a mass by 0.003 dex or less up to `10^11.5 Msun` and by up to 0.026 dex at the mass above which the target holds one galaxy, and it narrows the scatter of the highest ranks from 0.150 to 0.147 dex. The target itself is extrapolated in that bin, whose lower edge is about `10^11.7 Msun`: its stated validity ends at `10^11.5 Msun`.

### Beside Observations

The two runs with scatter, `z ≈ 0.04`, with `log10[M*/(h^-2 Msun)] = log10(StellarMass × 10^10 × h)`. Mass ranges and thresholds below are in that unit. Satellite-fraction differences are absolute; differences in the projected correlation function `wp(rp)` are relative to the observation, at projected separation `rp` (both Mpc/h). Never tuned; no pass mark.

| Compared with | Sample | Millennium | mini-Uchuu |
|---|---|---|---|
| Zu & Mandelbaum (2015), Type 1 satellite fraction | by mass | 0.05–0.10 low at 9.4–10.6; 0–0.05 high above; 8.5–9.4 omitted, as the catalogue misses part of the target there | 0.05–0.17 low at 8.5–11.2; level at 11.2–11.4; 0.05 low above (four galaxies) |
| Satellite fraction derived from Yang et al.'s (2012) mass functions (edges lowered to Chabrier, most massive member central) | by mass | 0.07–0.13 low at 9–10; 0–0.05 high at 10–11; 0.02 low at 11–11.5 | 0.04–0.15 low |
| Hearin et al. (2014), `wp` | above 10.6 | about 5–60% high at every measured separation | about 5–60% high at every measured separation |
| Hearin et al. (2014), `wp` | above 9.8 and 10.2 | within about 10% below 0.4, then up to ~40% high | 10–20% low below 1.2; within about 10% to 7; then 5–35% high |
| Farrow et al. (2015), `wp`, inside 0.3 and beyond 4 | 9.5–10.5 | 20–70% low inside 0.3; 15–40% low beyond 4 | 20–70% low inside 0.3; 15–40% low beyond 4 |
| Farrow et al. (2015), `wp`, between 0.3 and 4 | 9.5–10.5 | 24% low to 2% high at 9.5–10; at 10–10.5 up to 21% high at 0.5–2.9 | 5–35% low |
| Farrow et al. (2015), `wp` | 10.5–11 | up to 55% high at 0.15–2.5; 10–40% low beyond 4 | within 20% below 4; 10–40% low beyond 4 |

mini-Uchuu's Type 1 satellite fraction is 0.05–0.10 below Millennium's (9.4–11.4), and its threshold clustering up to 30% weaker. Missing orphans (lost subhaloes whose galaxies would survive) are a possible, untested cause of what is low: lower-mass satellites, small scales. Mass estimators, redshift and satellite definitions differ.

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
