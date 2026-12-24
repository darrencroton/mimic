# SHAM Model Package

This package assigns stellar masses, and optionally black hole masses, to halo catalogues by subhalo abundance matching (SHAM): it orders the halos and subhalos of a snapshot by a halo property and gives each the mass at which a target mass function reaches the same number density, so that the most massive galaxies live in the halos with the largest value of the property. There is no star formation, gas or merger physics.

A run lists up to four modules, in this order:

| Module | Phase | Job |
|---|---|---|
| [`sham_halo_history`](modules/sham_halo_history/README.md) | `pre_timestep` | Measures the history of every branch: peak velocity and mass, the peak mass at every snapshot, resolution, mergers |
| [`sham_retire_orphans`](modules/sham_retire_orphans/README.md) | `pre_timestep` | Survival module: drops every galaxy whose subhalo is lost |
| [`sham_match_stellar_mass`](modules/sham_match_stellar_mass/README.md) | `post_snapshot` | Gives the rows of each output snapshot a stellar mass |
| [`sham_match_black_hole_mass`](modules/sham_match_black_hole_mass/README.md) | `post_snapshot` | Gives them a black hole mass, in an order that may be correlated with the property instead of equal to it |

The first two run together or not at all, under either driver, and need `model.seed_all_subhalos: true`. Each matching module is optional and needs both of them. Matching needs the whole snapshot at once, so it runs only under the horizontal driver. Startup refuses any other order. See the [Developer Guide](../../docs/DEVELOPER-GUIDE.md#creating-physics-modules) for the model-package pattern and the [sage16 package](../sage16/README.md) for a physics model at production scale.

## Scientific Status

- **Targets.** The shipped runs that match stellar masses alone use one published function, measured at low redshift; the example with both quantities uses made-up targets. A Schechter target applies only to output snapshots inside a declared redshift window (`ShamTargetRedshiftMax`); startup fails if any output snapshot lies outside it. A target may instead be a table with a mass function at several redshifts.
- **Scatter.** Each quantity can scatter in log mass at a fixed rank. The target is then deconvolved first, so the scattered masses still follow it, as closely as the deconvolution allows. The shipped runs that match stellar masses alone have zero scatter; the example with both quantities scatters each of them.
- **Halos of the catalogue only.** The rows matched are Type 0 (FoF central) and Type 1 (resolved subhalo). With `model.seed_all_subhalos: true` core creates a galaxy on every halo that inherits none, so every halo of the catalogue has a row. A galaxy leaves the run when its subhalo is lost.
- **No observational parity claim.** The matched rows reproduce their target by construction, within four limits. The halos of the box are a finite sample of it. It holds only inside the target's range of mass, so candidates too many for the target get no mass (status -2). Where the resolved candidates run out before the target does, the ranks below them have no row, so the target is not followed below the mass at which they run out; with scatter, the masses those ranks would have given are missing above that point too. `leakage_log_mass` in the `SHAM audit` line shows how far up that reaches: it is the mass above which they would have added less than 5%. Last, with scatter the deconvolution leaves an error, which `reconvolution_dex` in the same line gives; it does not measure the rows that are missing. Nothing here claims that the resulting clustering, satellite fractions or stellar-to-halo relation match observations. The fixture run files use a small synthetic population that is not a complete cosmological volume, and no real-box result has been measured with these modules (see [First Real-Data Measurement](#first-real-data-measurement)).

Each module's README is its exact contract: parameters, properties, statuses, log lines and failure rules.

## Target and Conventions

The target of the shipped runs that match stellar masses alone is the Baldry et al. (2012) GAMA `z < 0.06` double Schechter stellar mass function (Chabrier IMF, stated validity `10^8` to `10^11.5 Msun`):

```text
Phi(M) dM = exp(-M/Ms) [phi1 (M/Ms)^alpha1 + phi2 (M/Ms)^alpha2] dM/Ms
log10 Ms = 10.66, phi1 = 3.96e-3, alpha1 = -0.35, phi2 = 0.79e-3, alpha2 = -1.47
```

with `Ms` in physical `Msun` and `phi` in physical `Mpc^-3`, both for the paper's `h = 0.7` (`ShamTargetHubble`). Observed stellar masses scale as `h^-2` and number densities as `h^3`, so at init `sham_match_stellar_mass` converts the published values to the simulation's `h_sim` (`Hubble_h`):

```text
log10 Ms_sim = ShamTargetLogMstar + 2 log10(h_obs / h_sim)
phi_i_sim    = phi_i (h_sim / h_obs)^3
```

For micro-Uchuu (`h_sim = 0.6774`) this gives `log10 Ms_sim = 10.68851`, `phi1_sim = 3.58870e-3` and `phi2_sim = 7.15927e-4 Mpc^-3`. The cumulative density is `n(>M) = integral_M^(120 Ms) Phi dM'`; at `h_sim = 0.6774`, `n(>10^8) = 3.031993e-2` and `n(>10^11.5) = 2.793662e-6 Mpc^-3`. Above the published fit range the analytic form is evaluated as written, up to `120 Ms`.

Units at the boundary: the simulation's `BoxSize` is comoving `Mpc/h`, so the physical density of zero-based rank `r` is `n_r = (r + 0.5) / BoxSize^3 * h_sim^3` in `Mpc^-3`; the rank's mass `M*` is the one with `n(>M*) = n_r`. At zero scatter `n` is the target above and `M*` is the assigned mass. With a scatter of `sigma` dex, `n` belongs to the deconvolved target instead, and the assigned mass is `log10 M = log10 M* + sigma g`, with `g` the row's Gaussian deviate. The assigned mass is physical `Msun`, stored as `StellarMass = M h_sim / 1e10` in Mimic's internal `1e10 Msun/h`.

The target is not extrapolated below `ShamTargetLogMassFloor`. The published validity floor is `10^8 Msun` at `h = 0.7`, which is `10^8.0285 Msun` at `h_sim = 0.6774` (`2 log10(0.7 / 0.6774) = 0.0285` dex), so the shipped floor of 8.0 admits 0.0285 dex below the published validity. The floor is kept as a physical mass at the simulation's `h`, the reading under which `n(>10^8) = 3.031993e-2 Mpc^-3` holds; converting the floor like `Ms` (adding `2 log10(h_obs / h_sim)`) is the alternative, recorded and not adopted.

## Candidates and Rank Property

A candidate is a Type 0 or Type 1 row with `ShamVpeak` at or above a completeness floor, set to where the catalogue's subhalos are resolved (`ShamMinVpeak`, 80 km/s for micro-Uchuu) or found at each output snapshot from the particle counts. Candidates are ordered across the whole snapshot, every FoF group together, from the highest value of the property down. Equal values are ordered by a hash of `ShamSeed`, the property and `UniqueGalaxyID`, so the result does not depend on row or FoF order.

The shipped stellar mass runs rank on `ShamVpeak`, the largest `Vmax` a galaxy has had along its branch (Reddick et al. 2013 favour peak circular velocity because it is set before stripping). The histories are accumulated at every processed snapshot, output or not, so the time before the first output snapshot counts. Seven other properties can be ranked on, among them the peak mass, the mass at an early epoch and the mass gained in major mergers.

## Output Contract

Every halo of the catalogue stays in the output, whatever the matching made of it. Consumers select the rows with a stellar mass by `ShamGhost == 0`:

| Property | Units | Meaning |
|---|---|---|
| `StellarMass` | `1e10 Msun/h` | Assigned stellar mass; 0 on every other row |
| `StellarMassStatus` | dimensionless | 1 assigned; 0 not a candidate; -1 rank property unresolved; -2 beyond the target, which holds too few objects to reach the row's rank; -3 not matched |
| `ShamGhost` | dimensionless | 0 where `StellarMassStatus` is 1; otherwise 1 |
| `BlackHoleMass` | `1e10 Msun/h` | Assigned black hole mass; 0 on every other row |
| `BlackHoleMassStatus` | dimensionless | As `StellarMassStatus`, for the black hole mass |

The other properties are the branch histories, below. A run without one of the matching modules leaves that module's properties at mass 0, status -3 and, for the stellar one, `ShamGhost` 1.

The log says what each matching module did: a `SHAM setup` line at startup, then a `SHAM floor` and a `SHAM audit` line at each output snapshot with the counts of every status, so a target that runs out before the candidates do is reported and never hidden. Several MPI tasks give the masses of a single-process run.

## Halo Histories

`sham_halo_history` writes `ShamVpeak`, `ShamMpeak`, the peak mass as it stood at every snapshot (`ShamMpeakHistory`), the first resolved snapshot, the velocities at the mass peak, whether the branch was ever a satellite, and the mass its major mergers brought in. Its README defines every property and merger rule, and how to read early mass, the epoch of the peak and formation redshift from the history. The README of `sham_retire_orphans` says how to add another survival module; a run needs exactly one.

`input/sham_mini-millennium.yaml` and `input/sham_mini-millennium-horizontal.yaml` run this pair alone. No row of theirs has a mass: every status is -3 and every `ShamGhost` is 1.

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
- `plots/`: eight snapshot figures for `mimic-plot.py` (no evolution figures; the registry in `plots/figures/__init__.py` is the source of truth), run with `mimic_venv/bin/python plot/mimic-plot/mimic-plot.py --param-file models/sham/input/sham_micro-uchuu-horizontal.yaml` on that run's output (see [Plots](#plots)).

## Build, Run, and Test

The matching runs are horizontal-only. Build the fixture pair and run from the repository root (the run file's `simulation.config` is repository-relative); output lands in `output/sham-micro-uchuu-ascii-horizontal/`:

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

`make tests-snapshot-global-sham` builds the fixture pair as a test build and runs every unit test of the package and the integration tests of the two matching modules, then builds `mini-millennium-horizontal` and runs the integration test of the history pipeline. `make tests-snapshot-global` includes it. The integration tests run the executable on the committed fixtures and compare every row with values calculated from the definitions or, for the histories, worked out by hand; one of them runs the shipped fixture run file as it stands. The micro-Uchuu fixture has one Type 1 galaxy, which is matched at snapshots 4 and 5; the unit tests match more of them on synthetic rows. The integration tests report NA (not applicable) under `MODEL=sham` with a simulation other than their fixture's.

The real-box run needs the micro-Uchuu horizontal dataset (`simulations/micro-uchuu-horizontal/snapshots`) and its own build:

```bash
make MODEL=sham SIMULATION=micro-uchuu-horizontal
./mimic models/sham/input/sham_micro-uchuu-horizontal.yaml
```

## Plots

The package registers eight snapshot figures and no evolution figures (`plots/figures/__init__.py` is the source of truth). The SHAM figures need the output of a run that lists `sham_match_stellar_mass`: without it there are no stellar masses to draw. Every SHAM figure selects the sample with `ShamGhost == 0` and reads stellar mass as `log10(StellarMass * 1e10 / h)` in physical `Msun`. Run them on the real-box output:

```bash
mimic_venv/bin/python plot/mimic-plot/mimic-plot.py \
  --param-file models/sham/input/sham_micro-uchuu-horizontal.yaml
```

| Figure | Content |
|---|---|
| `stellar_mass_function` | The sample's stellar mass function against the configured double Schechter target (read from `modules.parameters` and converted to the simulation's `h` exactly as the module converts it), the Baldry et al. (2008) band and a dotted line at `ShamTargetLogMassFloor`. If the target is a table, neither line is drawn and the legend says so |
| `sham_stellar_halo_relation` | Stellar mass against `ShamMpeak` and `ShamVpeak`, centrals (Type 0) and satellites (Type 1) separately, with the running median and 16th-84th percentile band |
| `sham_satellite_fraction` | The Type 1 fraction of the sample against stellar mass (the model keeps no Type 2 rows) |
| `sham_correlation_function` | `xi(r)` by stellar-mass threshold (profile key `mass_thresholds`, default `10^10` and `10^10.5 Msun`) from the shared `correlation_function` helper, each sample labelled with its number density; needs the whole box |
| `halo_mass_function`, `spin_distribution`, `velocity_distribution`, `spatial_distribution` | Halo diagnostics, unchanged |

The earlier `smf_evolution`, `stellar_mass_density_evolution` and `hmf_evolution` figures are removed because the shipped run writes one epoch and evolution figures have nothing to show; `halo_occupation` is removed because the occupation figure belongs to the `hod` package. The profiles are `plots/profiles/default.yaml` and `micro-uchuu-horizontal_plot_profile.yaml`.

## First Real-Data Measurement

Measured on 2026-10-04 on macOS (arm64), single process, from `models/sham/input/sham_micro-uchuu-horizontal.yaml` on the real 100 Mpc/h box (`h = 0.6774`, volume `(100 / 0.6774)^3 = 3.2171e6 Mpc^3`). These results were made by the package's earlier matching module, without `model.seed_all_subhalos`, and the package no longer makes them:

| Quantity | Value |
|---|---|
| Wall clock | 5.25 s |
| Peak resident set size | 2.30 GB |
| Output population at snapshot 49 | 557,669 rows (all Type 0 or 1) |
| Audit line | `SHAM audit z=0.0005 candidates=74596 assigned=74596 masked=0` |
| Candidate density | `0.02319 Mpc^-3` (below the target's floor density `n(>10^8) = 0.03032 Mpc^-3`, so nothing is masked) |
| Lowest assigned mass | `log10 M* = 8.271` (physical `Msun`) |
| Highest assigned mass | `log10 M* = 11.655` |
| Memory-leak lines | none |

The candidate count, 74,596 rows with `ShamVpeak >= 80 km/s` (peak accumulated over all 50 processed snapshots), lies inside the bracket the catalogue implies: at least 44,802 (the 44,978 catalogue rows with `Vmax >= 80` at snapshot 49, less the 176 subhalos whose branch never carried a galaxy and so are never candidates; a row's peak is never below its current `Vmax`) and at most 75,117 by an all-ancestor bound. Every row with `ShamGhost == 0` has `ShamVpeak >= 80`, every one with `ShamGhost == 1` has `StellarMass == 0`, and the largest `ShamVpeak` among non-members is 79.99 km/s.

Without `model.seed_all_subhalos` core creates a galaxy only for an FoF central that has no surviving progenitor galaxy, so a subhalo branch that never carried a galaxy has no row. In this run all 38,382 centrals with `Vmax >= 80 km/s` were present, but only 6,420 of the 6,596 such subhalos, so 176 (2.7%) were never candidates; 3,597 of the catalogue's 561,266 rows had no output row. The rank shift this caused is at most a few hundred among the 74,596 candidates, so stellar masses barely moved, while the satellite fraction and the clustering were biased low at the percent level.

The stellar mass function of the sample, counted in 0.25 dex bins of physical `M*` and compared with the target's expectation for the same bins and volume, `V [n(>M_lo) - n(>M_hi)]` with `n(>M)` integrated in double precision by a script that tested that module and was removed with it:

| `log10 M*` bin | Counted | Expected | Difference |
|---|---|---|---|
| 8.00 to 8.25 | 0 | 21,399.3 | -21,399.3 (below the lowest assigned mass) |
| 8.25 to 8.50 | 14,844 | 16,391.1 | -1,547.1 (bin only partly populated) |
| 8.50 to 8.75 | 12,602 | 12,602.0 | +0.0 |
| 8.75 to 9.00 | 9,758 | 9,757.4 | +0.6 |
| 9.00 to 9.25 | 7,653 | 7,653.3 | -0.3 |
| 9.25 to 9.50 | 6,139 | 6,139.1 | -0.1 |
| 9.50 to 9.75 | 5,101 | 5,101.0 | -0.0 |
| 9.75 to 10.00 | 4,440 | 4,440.1 | -0.1 |
| 10.00 to 10.25 | 4,036 | 4,035.4 | +0.6 |
| 10.25 to 10.50 | 3,692 | 3,692.9 | -0.9 |
| 10.50 to 10.75 | 3,125 | 3,124.9 | +0.2 |
| 10.75 to 11.00 | 2,113 | 2,112.3 | +0.7 |
| 11.00 to 11.25 | 908 | 908.6 | -0.6 |
| 11.25 to 11.50 | 176 | 175.8 | +0.2 |
| 11.50 to 11.75 | 9 | 8.9 | +0.1 |
| 11.75 to 12.00 | 0 | 0.05 | -0.05 |

Above the lowest assigned mass the counts follow the target to better than one galaxy per bin (the expected number above `log10 M* = 8.271` is 74,595.5 against 74,596 assigned). That is what a rank match should return, since the ranks are the cumulative density by construction; the two lowest bins differ because the ranked population ends where the candidate list ends, at `10^8.27 Msun`, above the `10^8` floor. The check shows that module, its table inversion and its unit conversions were consistent on 75 thousand real rows. It is a target-recovery check on the ranked population, not an observational parity claim: it says nothing about whether the halo catalogue's clustering or satellite fractions match observations. The measurement is dated.

## Follow-ups

- **Real-box measurement.** The matching modules, which run with every subhalo seeded, have not been measured on the real micro-Uchuu box.
- **Orphans.** An orphan-inclusive mode would keep Type 2 rows as candidates for a limited time after their subhalo is lost, which matters for small-scale clustering in catalogues with limited resolution.

## References

- Conroy, Wechsler & Kravtsov (2006), ApJ 647, 201: subhalo abundance matching and the ranking construction
- Vale & Ostriker (2006), MNRAS 371, 1173: matching luminosity functions to (sub)halo mass functions
- Behroozi, Conroy & Wechsler (2010), ApJ 717, 379: abundance matching and its uncertainties, including scatter
- Reddick et al. (2013), ApJ 771, 30: peak circular velocity as the ranking proxy and the role of scatter
- Baldry et al. (2012), MNRAS 421, 621: the GAMA `z < 0.06` double Schechter stellar mass function used as the target
