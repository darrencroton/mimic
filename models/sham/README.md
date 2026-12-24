# SHAM Model Package

This package assigns stellar masses to halo catalogues by subhalo abundance matching (SHAM): it ranks the resolved halos and subhalos of a snapshot by a halo property and gives each the stellar mass at which an observed stellar mass function reaches the same number density, so that the most massive galaxies live in the halos with the largest proxy. There is no star formation, gas or merger physics; the stellar mass is a function of the halo's rank alone.

The matching is done by one module, `sham_rank_match`, which runs only under the horizontal driver, because the rank needs the whole snapshot at once (the `modules.post_snapshot` phase). Its shipped run files target the committed micro-Uchuu horizontal fixture and the real 100 Mpc/h micro-Uchuu box.

Two further modules, `sham_halo_history` and `sham_retire_orphans`, measure the halo history of every branch under either driver and match nothing (see [Halo Histories](#halo-histories)). `sham_rank_match` does not use them and cannot run with them. See the [Developer Guide](../../docs/DEVELOPER-GUIDE.md#creating-physics-modules) for the model-package pattern and the [sage16 package](../sage16/README.md) for a physics model at production scale.

## Scientific Status

`sham_rank_match` is a calibrated-target rank match with these deliberate limits:

- **Cross-sectional.** One observed target, measured at low redshift, is applied only to output snapshots inside a declared redshift window (`ShamTargetRedshiftMax`); startup fails if any output snapshot lies outside it. There is no redshift evolution of the target.
- **Zero scatter.** Stellar mass is a monotonic function of rank; there is no intrinsic scatter between the proxy and stellar mass, and therefore no deconvolution.
- **Resolved only.** Candidates are Type 0 (FoF central) and Type 1 (resolved subhalo) rows. Orphans (Type 2 rows whose subhalo is no longer resolved) are retired before every FoF step, so a galaxy leaves the sample when its subhalo does. By default core creates a galaxy only for an FoF central that has no surviving progenitor galaxy (`descendant_gets_new_galaxy()` in `src/core/inheritance.c`), and the run files of `sham_rank_match` keep that default, so a subhalo branch that never carried a galaxy never gets a row and never becomes a candidate. Measured on 2026-10-04 from the output of `./mimic models/sham/input/sham_micro-uchuu-horizontal.yaml` (snapshot 49, the real box; see [First Real-Data Measurement](#first-real-data-measurement)) against the snapshot-49 catalogue: all 38,382 centrals with `Vmax >= 80 km/s` are present, but only 6,420 of the 6,596 such subhalos are, so 176 (2.7%) are never candidates; 3,597 of the catalogue's 561,266 rows have no output row. The rank shift this causes is at most a few hundred among the 74,596 candidates, so stellar masses barely move, while the satellite fraction and the clustering are biased low at the percent level. The candidate set is therefore not the complete catalogue above the completeness floor. This is the default galaxy-creation rule, not a module defect. With [`model.seed_all_subhalos: true`](../../docs/USER-GUIDE.md#run-file-structure) core creates a galaxy on every halo that inherits none, satellites included; the rank match has not been measured with it (see [Follow-ups](#follow-ups)).
- **No observational parity claim.** The target is reproduced by construction on the ranked population; nothing here claims that the resulting clustering, satellite fractions or stellar-to-halo relation match observations. The fixture run file uses a small synthetic population that is not a complete cosmological volume; the real-box run is a target-recovery check on the ranked population (see [First Real-Data Measurement](#first-real-data-measurement)).

The module README (`modules/sham_rank_match/README.md`) is the exact contract, including the numerical and failure rules.

## Target and Conventions

The target is the Baldry et al. (2012) GAMA `z < 0.06` double Schechter stellar mass function (Chabrier IMF, stated validity `10^8` to `10^11.5 Msun`):

```text
Phi(M) dM = exp(-M/Ms) [phi1 (M/Ms)^alpha1 + phi2 (M/Ms)^alpha2] dM/Ms
log10 Ms = 10.66, phi1 = 3.96e-3, alpha1 = -0.35, phi2 = 0.79e-3, alpha2 = -1.47
```

with `Ms` in physical `Msun` and `phi` in physical `Mpc^-3`, both for the paper's `h = 0.7` (`ShamTargetHubble`). Observed stellar masses scale as `h^-2` and number densities as `h^3`, so at init the module converts the published values to the simulation's `h_sim` (`Hubble_h`):

```text
log10 Ms_sim = ShamTargetLogMstar + 2 log10(h_obs / h_sim)
phi_i_sim    = phi_i (h_sim / h_obs)^3
```

For micro-Uchuu (`h_sim = 0.6774`) this gives `log10 Ms_sim = 10.68851`, `phi1_sim = 3.58870e-3` and `phi2_sim = 7.15927e-4 Mpc^-3`. The cumulative density `n(>M) = integral_M^(120 Ms) Phi dM'` is tabulated once and inverted by bisection with log-log interpolation; at `h_sim = 0.6774`, `n(>10^8) = 3.031993e-2` and `n(>10^11.5) = 2.793662e-6 Mpc^-3`. Above the published fit range the analytic form is evaluated as written, up to `120 Ms`.

Units at the boundary: the simulation's `BoxSize` is comoving `Mpc/h`, so the physical rank density of zero-based rank `r` is `n_r = (r + 0.5) / BoxSize^3 * h_sim^3` in `Mpc^-3`; the matched mass `M*` is physical `Msun`, stored as `StellarMass = M* h_sim / 1e10` in Mimic's internal `1e10 Msun/h`.

## Candidates and Peak Proxy

The ranking proxy is `ShamVpeak`, the largest `Vmax` a row's galaxy has had along its resolved branch (Reddick et al. 2013 favour peak circular velocity because it is set before stripping). `ShamMpeak` tracks the peak `Mvir` the same way and is output for analysis but does not enter the rank. Both are accumulated at every processed snapshot, output or not, so the history before the first output snapshot counts.

A candidate is a Type 0 or Type 1 row with `ShamVpeak >= ShamMinVpeak`, a completeness floor in `km/s` set to where the catalogue's subhalos are resolved (80 km/s for micro-Uchuu). Candidates are ranked across the whole snapshot, every FoF group together, by descending `ShamVpeak`; exact ties go to the lower `UniqueGalaxyID`, so the result is deterministic and independent of row and FoF order.

## Masking Rule

The target is not extrapolated below `ShamTargetLogMassFloor`. The published validity floor is `10^8 Msun` at `h = 0.7`, which is `10^8.0285 Msun` at `h_sim = 0.6774` (`2 log10(0.7 / 0.6774) = 0.0285` dex), so the shipped floor of 8.0 admits 0.0285 dex below the published validity. The floor is kept as a physical mass at the simulation's `h`, the reading under which `n(>10^8) = 3.031993e-2 Mpc^-3` holds; converting the floor like `Ms` (adding `2 log10(h_obs / h_sim)`) is the alternative, recorded and not adopted. If a candidate's rank density exceeds `n(>10^ShamTargetLogMassFloor)` (the density at the floor mass, a physical mass at the simulation's `h`), that candidate and every lower rank are masked: they keep `StellarMass = 0` and `ShamGhost = 1`. The masked count is reported, never hidden. On a run whose candidate density stays below the floor density, nothing is masked and the ranked population reaches down to the mass at which the target's cumulative density equals the candidate density.

## Output Contract

This section describes a run of `sham_rank_match`; [Halo Histories](#halo-histories) describes a history-only run. Every row that exists stays in output, so the rank never drops a row (rows core never creates are described under [Scientific Status](#scientific-status)). Consumers select the matched sample with `ShamGhost == 0`:

| Property | Units | Meaning |
|---|---|---|
| `StellarMass` | `1e10 Msun/h` | Matched stellar mass for sample members; 0 otherwise |
| `ShamGhost` | dimensionless | 0 = rank-matched sample member; 1 = not a sample member (below `ShamMinVpeak`, masked, or at a non-output snapshot) |
| `ShamVpeak` | km/s | Peak `Vmax` along the branch (the ranking proxy) |
| `ShamMpeak` | `1e10 Msun/h` | Peak `Mvir` along the branch |

Each output snapshot logs one INFO line, `SHAM audit z=<z> candidates=<n> assigned=<a> masked=<m>`, so the completeness of the ranked population is read from the run rather than assumed. The module declares `snapshot_distribution: collective`: the rank, the audit counts and the failure agreement go through the snapshot collectives, so under several MPI tasks the rank is still taken over the whole snapshot, the masses are those of a single-process run, and the audit line (logged by the root task) carries whole-snapshot counts.

## Halo Histories

`sham_halo_history` and `sham_retire_orphans` run together in `modules.pre_timestep`, in that order, under the vertical or the horizontal driver, and need `model.seed_all_subhalos: true`:

| Module | Job |
|---|---|
| [`sham_halo_history`](modules/sham_halo_history/README.md) | Measures each branch: `ShamVpeak`, `ShamMpeak`, the peak mass as it stood at every snapshot (`ShamMpeakHistory`), the first resolved snapshot, the velocities at the mass peak, whether it was ever a satellite, and the mass its major mergers brought in. Its README defines every property and merger rule, and how to read early mass, the epoch of the peak and formation redshift from the history |
| [`sham_retire_orphans`](modules/sham_retire_orphans/README.md) | Survival module: drops every galaxy whose subhalo is lost, so the run holds exactly the halos of the catalogue. Its README says how to add another survival module |

A run needs exactly one survival module, after `sham_halo_history`. Startup refuses any other order, and refuses `sham_rank_match` beside either module, because it retires lost galaxies itself.

`input/sham_mini-millennium.yaml` and `input/sham_mini-millennium-horizontal.yaml` are history-only runs of this pair. No matching module runs in them, so `StellarMass` and `ShamGhost` keep their default 0 on every row and mean nothing: `ShamGhost == 0` does not mark a matched sample there. The other way round, the properties that only `sham_halo_history` writes keep their unset values in a `sham_rank_match` run.

What the catalogue's halo mass and `Len` are, and how its main branch was chosen, differs between simulations: see the section on them in each `simulations/<name>/README.md`.

## Parameters

`sham_halo_history` takes two parameters, `ShamHistoryMinParticles` and `ShamMajorMergerRatio`, which [its README](modules/sham_halo_history/README.md#parameters) defines, and `sham_retire_orphans` takes none. `sham_rank_match` takes the nine below; all nine are required in `modules.parameters` and must be finite.

| Parameter | Units | Domain | Meaning |
|---|---|---|---|
| `ShamTargetLogMstar` | log10(Msun) at `h_obs` | finite | Schechter mass `Ms` |
| `ShamTargetPhi1` | Mpc^-3 at `h_obs` | `> 0` | First normalisation |
| `ShamTargetAlpha1` | dimensionless | finite | First faint-end slope |
| `ShamTargetPhi2` | Mpc^-3 at `h_obs` | `> 0` | Second normalisation |
| `ShamTargetAlpha2` | dimensionless | finite | Second faint-end slope |
| `ShamTargetHubble` | dimensionless | `(0, 2)` | `h_obs` of the published fit |
| `ShamTargetLogMassFloor` | log10(Msun) at `h_sim` | `10^x < 120 Ms_sim` | Lowest assignable mass; denser ranks are masked |
| `ShamTargetRedshiftMax` | dimensionless | finite | Largest output-snapshot redshift the target may be applied at |
| `ShamMinVpeak` | km/s | `> 0` | Candidate completeness floor on `ShamVpeak` |

No parameter is converted through `parameter_units.yaml`; the package has none.

## Package Contents

- `model_properties.yaml`: `StellarMass`, `ShamVpeak`, `ShamMpeak` and `ShamGhost`, and the eight branch-history properties that only `sham_halo_history` writes.
- `input/sham_micro-uchuu-ascii-horizontal.yaml`: the fixture run file (Baldry et al. 2012 target, `ShamTargetLogMassFloor 8.0`, `ShamMinVpeak 80`, and a widened `ShamTargetRedshiftMax 0.2` so every fixture snapshot, `z = 0.1943` to `0.0005`, is assigned).
- `input/sham_micro-uchuu-ascii-horizontal-realdata.yaml`: the real 100 Mpc/h micro-Uchuu box through `micro-uchuu-ascii-horizontal`'s own dataset (horizontal HDF5 version 3, converted from Consistent-Trees ASCII), with the module settings of `sham_micro-uchuu-horizontal.yaml` (one output epoch, snapshot 49); it names no `simulation.config`, so it reads the real dataset behind the package's `snapshots` link rather than the committed fixture.
- `input/sham_micro-uchuu-horizontal.yaml`: the real 100 Mpc/h micro-Uchuu box (horizontal HDF5 version 3) with `snapshot_list: [49]` (`z = 0.0005`), `ShamTargetRedshiftMax 0.1` and `ShamMinVpeak 80`. Snapshot 49 is the single output epoch chosen for the first real-data measurement: it has the lowest redshift and is closest to the GAMA sample. Snapshots 46, 47 and 48 (`z = 0.093`, `0.046` and `0.022`) also satisfy the window and could be listed, so one epoch is a choice, not a consequence of the window. The peak history is still accumulated over every processed snapshot.
- `input/sham_mini-millennium.yaml` and `input/sham_mini-millennium-horizontal.yaml`: the history-only run on mini-Millennium, under the vertical and the horizontal driver, at eight output snapshots.
- `modules/sham_rank_match/`: the module, its README, its unit and integration tests and the independent reference `_tests/sham_rank_match_reference.py`.
- `modules/sham_halo_history/` and `modules/sham_retire_orphans/`: the two history modules, each with its README and unit tests.
- `shared/`: `sham_history.h` and `.c`, the quantities read from a branch's peak-mass history; `sham_pipeline.h` and `.c`, the order rule of the history modules and the list of survival modules.
- `modules/_tests/`: the package's C test fixture `sham_test_fixtures.h` (shipped parameters, `BoxSize` and `h` of the fixture, log capture), the unit test of the order rule and the integration test of the history pipeline.
- `plots/`: eight snapshot figures for `mimic-plot.py` (no evolution figures; the registry in `plots/figures/__init__.py` is the source of truth), run with `mimic_venv/bin/python plot/mimic-plot/mimic-plot.py --param-file models/sham/input/sham_micro-uchuu-horizontal.yaml` on that run's output (see [Plots](#plots)).

## Build, Run, and Test

`sham_rank_match` is horizontal-only. To run it, build the fixture pair and run from the repository root (the run file's `simulation.config` is repository-relative); output lands in `output/sham-micro-uchuu-ascii-horizontal/`:

```bash
make MODEL=sham SIMULATION=micro-uchuu-ascii-horizontal
./mimic models/sham/input/sham_micro-uchuu-ascii-horizontal.yaml
```

The history-only run needs the mini-Millennium trees and no horizontal data; output lands in `output/sham-mini-millennium/`:

```bash
make MODEL=sham SIMULATION=mini-millennium
./mimic models/sham/input/sham_mini-millennium.yaml
```

Validation and the unit test of `sham_rank_match` (run by path with the selectors exported, since the runner otherwise falls back to the default pair):

```bash
make MODEL=sham SIMULATION=micro-uchuu-ascii-horizontal validate-modules lint-parameters check-generated
make MODEL=sham SIMULATION=micro-uchuu-ascii-horizontal TEST_BUILD=yes mimic
MODEL=sham SIMULATION=micro-uchuu-ascii-horizontal tests/unit/run_tests.sh \
  models/sham/modules/sham_rank_match/_tests/test_unit_sham_rank_match.c
MODEL=sham SIMULATION=micro-uchuu-ascii-horizontal \
  mimic_venv/bin/python3 models/sham/modules/sham_rank_match/_tests/test_integration_sham_rank_match.py
```

The selectors on the integration-test line are required: under `MODEL=sham` with any other simulation every fixture case reports NA (not applicable), and under another model a SKIP; only the pure-Python table case runs.

`make tests-snapshot-global` builds this pair and runs the package's unit tests and this integration test by path, then builds `mini-millennium-horizontal` and runs the integration test of the history pipeline (`make tests-snapshot-global-sham` runs only that group). The integration test of `sham_rank_match` runs the fixture run file from a temporary copy and checks, per `UniqueGalaxyID` in the HDF5 output: every assigned `log10 StellarMass` against the independent reference within `1e-4`; the `ShamGhost` and `StellarMass` rules for masked rows and rows below the completeness floor (a derivative run file with `ShamMinVpeak 194.5` and `ShamTargetLogMassFloor 11.6` exercises both); that no Type 2 row is written and that the two snapshot-4 FoF centrals the fixture merges into a snapshot-5 halo are written at snapshot 4 and absent at snapshot 5; that every row's `ShamVpeak` equals the maximum `Vmax` along its branch, recomputed from the fixture's own `FirstProgenitor` links; bitwise-identical repeat runs; cross-FoF tie handling on a copy of the fixture whose `Vmax` is flattened through h5py; startup rejection of an output snapshot above `ShamTargetRedshiftMax` and of a missing `pre_timestep` entry; and leak-free runs. The fixture has no Type 1 galaxies, so Type 1 inheritance is covered by the unit test's synthetic rows and by the non-automated real-box measurement (61,295 Type 1 rows, of which 16,540 are sample members), not by the integration test. One case is pure Python (the unit test's reference table must equal what `sham_rank_match_reference.py` computes) and runs under any pair; the others report NA under `MODEL=sham` with any simulation other than `micro-uchuu-ascii-horizontal`, and SKIP under another model.

The real-box run needs the micro-Uchuu horizontal dataset (`simulations/micro-uchuu-horizontal/snapshots`) and its own build:

```bash
make MODEL=sham SIMULATION=micro-uchuu-horizontal
./mimic models/sham/input/sham_micro-uchuu-horizontal.yaml
```

## Plots

The package registers eight snapshot figures and no evolution figures (`plots/figures/__init__.py` is the source of truth). The SHAM figures need the output of a `sham_rank_match` run: a history-only run has no stellar masses to draw. Every SHAM figure selects the sample with `ShamGhost == 0` and reads stellar mass as `log10(StellarMass * 1e10 / h)` in physical `Msun`. Run them on the real-box output:

```bash
mimic_venv/bin/python plot/mimic-plot/mimic-plot.py \
  --param-file models/sham/input/sham_micro-uchuu-horizontal.yaml
```

| Figure | Content |
|---|---|
| `stellar_mass_function` | The sample's stellar mass function against the configured double Schechter target (read from `modules.parameters` and converted to the simulation's `h` exactly as the module converts it), the Baldry et al. (2008) band and a dotted line at `ShamTargetLogMassFloor` |
| `sham_stellar_halo_relation` | Stellar mass against `ShamMpeak` and `ShamVpeak`, centrals (Type 0) and satellites (Type 1) separately, with the running median and 16th-84th percentile band |
| `sham_satellite_fraction` | The Type 1 fraction of the sample against stellar mass (the model keeps no Type 2 rows) |
| `sham_correlation_function` | `xi(r)` by stellar-mass threshold (profile key `mass_thresholds`, default `10^10` and `10^10.5 Msun`) from the shared `correlation_function` helper, each sample labelled with its number density; needs the whole box |
| `halo_mass_function`, `spin_distribution`, `velocity_distribution`, `spatial_distribution` | Halo diagnostics, unchanged |

The earlier `smf_evolution`, `stellar_mass_density_evolution` and `hmf_evolution` figures are removed because the shipped run writes one epoch and evolution figures have nothing to show; `halo_occupation` is removed because the occupation figure belongs to the `hod` package. The profiles are `plots/profiles/default.yaml` and `micro-uchuu-horizontal_plot_profile.yaml`.

## First Real-Data Measurement

Measured on 2026-10-04 on macOS (arm64), single process, from `models/sham/input/sham_micro-uchuu-horizontal.yaml` on the real 100 Mpc/h box (`h = 0.6774`, volume `(100 / 0.6774)^3 = 3.2171e6 Mpc^3`):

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

The stellar mass function of the sample, counted in 0.25 dex bins of physical `M*` and compared with the target's expectation for the same bins and volume, `V [n(>M_lo) - n(>M_hi)]` with `n(>M)` from the double-precision reference of `_tests/sham_rank_match_reference.py`:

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

Above the lowest assigned mass the counts follow the target to better than one galaxy per bin (the expected number above `log10 M* = 8.271` is 74,595.5 against 74,596 assigned). That is what a rank match should return, since the ranks are the cumulative density by construction; the two lowest bins differ because the ranked population ends where the candidate list ends, at `10^8.27 Msun`, above the `10^8` floor. The check shows the module, the table inversion and the unit conversions are consistent on 75 thousand real rows. It is a target-recovery check on the ranked population, not an observational parity claim: it says nothing about whether the halo catalogue's clustering or satellite fractions match observations. The measurement is dated and goes stale if the module or the dataset changes.

## Follow-ups

- **Scatter.** Intrinsic log-normal scatter between the proxy and stellar mass, with the target deconvolved so the scattered population still reproduces it, is the recorded next extension.
- **Galaxy seeding.** By default core creates a galaxy only on a FoF central, so subhalo branches that never carried one are missing from the rank match's candidates (176 of 6,596 subhalos above the completeness floor on the real box, see [Scientific Status](#scientific-status)). `model.seed_all_subhalos: true` puts a galaxy on every halo that inherits none. The history-only run files set it; running and measuring `sham_rank_match` with it is open.
- **Orphans.** An orphan-inclusive mode would keep Type 2 rows as candidates for a limited time after their subhalo is lost, which matters for small-scale clustering in catalogues with limited resolution.

## References

- Conroy, Wechsler & Kravtsov (2006), ApJ 647, 201: subhalo abundance matching and the ranking construction
- Vale & Ostriker (2006), MNRAS 371, 1173: matching luminosity functions to (sub)halo mass functions
- Behroozi, Conroy & Wechsler (2010), ApJ 717, 379: abundance matching and its uncertainties, including scatter
- Reddick et al. (2013), ApJ 771, 30: peak circular velocity as the ranking proxy and the role of scatter
- Baldry et al. (2012), MNRAS 421, 621: the GAMA `z < 0.06` double Schechter stellar mass function used as the target
