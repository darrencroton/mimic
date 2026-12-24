# `sham_match_stellar_mass`

Gives the haloes and subhaloes of each output snapshot a stellar mass by abundance matching. The rows above a floor in peak velocity are ordered by a halo property, and the row of rank `K` gets the mass above which the target stellar mass function holds `(K + 1/2) / V` objects per unit volume. Scatter in mass at a fixed rank is optional, and the scattered masses still follow the target.

## Processing Contract

- Supported mode: `process_snapshot`, once in `modules.post_snapshot`, so only under the horizontal driver and only with `input.forest_chunks: 1`
- Runs across MPI tasks (`snapshot_distribution: collective`): ranks, counts and the floor are those of the whole snapshot
- At every snapshot, first resets its own properties on every row. At an output snapshot it then matches; at any other it does nothing more
- Writes masses and statuses only once the whole snapshot has been matched on every task

## Ordering

**Enforced at init (the run is refused with an ERROR)** by `sham_check_matching_order()` of `../../shared/sham_pipeline.h`:

1. `modules.pre_timestep` must hold [`sham_halo_history`](../sham_halo_history/README.md) and one survival module, as that module's order rule says. `sham_rank_match` may not be listed.
2. The module may be listed once in `modules.post_snapshot` and in no other phase.
3. If [`sham_match_black_hole_mass`](../sham_match_black_hole_mass/README.md) is listed too, it must come after this module.

## Properties

- Reads: `Type`, `UniqueGalaxyID`, `ShamVpeak`, the property it ranks on, and `ShamNpeak` when the floor is found
- Writes, all of them output:

| Property | Type, units | Meaning | Reset value |
|---|---|---|---|
| `StellarMass` | float, 1e10 Msun/h | The assigned mass | 0 |
| `StellarMassStatus` | int | What became of the row, below | -3 |
| `ShamGhost` | int | 0 where `StellarMassStatus` is 1, otherwise 1 | 1 |

| Status | Meaning |
|---|---|
| 1 | A mass was assigned |
| 0 | Not in the catalogue: below the floor, or not a halo or subhalo of this snapshot |
| -1 | In the catalogue, but the property ranked on is not resolved for this row |
| -2 | In the catalogue and resolved, but the target function holds too few objects to reach its rank |
| -3 | The snapshot was not matched |

Unresolved rows rank after every resolved one, so they take no mass from a resolved row.

## Parameters

A parameter is refused at startup if it is outside its domain, missing where it is needed, or given where it is not read. The message names the module, the parameter and the value.

### The population and the random numbers

| Parameter | Domain | Meaning |
|---|---|---|
| `ShamSeed` | integer, 0 to 2147483647; required | Seed of the scatter and of the order of equal values |
| `ShamPersistentScatter` | 0 or 1; required | 1 gives a branch the same scatter deviate at every snapshot, 0 a new one at each |
| `ShamMinVpeak` | from 1 to below 10000 km/s | A fixed floor in `ShamVpeak` |
| `ShamCompletenessFraction` | above 0, at most 1 | With `ShamMinParticles`: the floor is found at each output snapshot, so that in every bin of `ShamVpeak` above it with 100 rows or more, at least this fraction of the rows reached that many particles |
| `ShamMinParticles` | integer, at least 1 | See above |

Give `ShamMinVpeak`, or the other two together. `../../shared/sham_population.h` defines how the floor is found. A run stops at an output snapshot that has rows but no bin to set the floor.

### The property ranked on

| Parameter | Domain | Meaning |
|---|---|---|
| `ShamStellarMassProperty` | a name of the table below; required | The property, highest first |
| `ShamStellarMassAlpha` | finite; with `valpha` alone | The exponent `alpha` |
| `ShamStellarMassEpoch` | redshift, 0 or more; with `mass_at_epoch` alone | The epoch. The snapshot nearest in redshift is used, the earlier of two equally near. It may not come after an output snapshot |

| Name | Property | Unresolved when |
|---|---|---|
| `vpeak` | `ShamVpeak` | never |
| `mpeak` | `ShamMpeak` | never |
| `vmax` | `Vmax` | never |
| `mvir` | `Mvir` | never |
| `valpha` | `Vvir (Vmax / Vvir)^alpha`, both at the mass peak | either velocity is 0 |
| `mass_at_epoch` | the running peak mass at the epoch | the branch had not reached `ShamHistoryMinParticles` by then |
| `major_merger_mass` | `ShamMajorMergerMass` | the branch never reached `ShamHistoryMinParticles` |
| `formation_redshift` | when the peak-mass history first reached half its last value | the history does not hold that moment |

`../../shared/sham_rank_property.h` has the full definitions. Rows with equal values are ordered by a hash of the seed, the property and `UniqueGalaxyID`.

### The scatter

`ShamStellarMassScatter` (required) is the width in dex of a Gaussian in log mass at a fixed rank: 0, or from 0.001 to 1. The target is first deconvolved with it, so that the scattered masses follow the target itself. A steep target with wide scatter cannot be deconvolved exactly; `reconvolution_dex` in the log says how far off it is.

### The target

Give a table or all eight Schechter parameters, never both.

| Parameter | Domain | Meaning |
|---|---|---|
| `ShamStellarMassTargetTable` | path, from the directory Mimic runs in | A table of the mass function |
| `ShamStellarMassTargetRedshift` | `snapshot`, or a redshift inside the table; required with a table | The redshift the table is read at: each output snapshot's own, or this one |

A table file holds four header lines, each once: `# source: <words>`, `# h: <number>`, `# mass_h_power: <number>` and `# phi_h_power: <number>`. Every other line that begins with `#`, and every blank line, is ignored. Each data row holds `z`, `log10 M [Msun]` and `log10 phi [Mpc^-3 dex^-1]`. Masses scale with `h` to the power `mass_h_power` and densities to the power `phi_h_power`. `../../shared/sham_target_table.h` states the rules for the rows. Every output snapshot must lie inside the table when it is read at `snapshot`.

| Parameter | Domain | Meaning |
|---|---|---|
| `ShamTargetLogMstar` | finite | `log10 M* [Msun]` |
| `ShamTargetPhi1`, `ShamTargetPhi2` | 0 or more, one of them above 0 | Normalisations `[Mpc^-3]` |
| `ShamTargetAlpha1`, `ShamTargetAlpha2` | see below | Slopes |
| `ShamTargetHubble` | above 0 | The `h` the fit assumes; masses scale as `h^-2` and densities as `h^3` |
| `ShamTargetLogMassFloor` | below `log10(120 M*)` | Lowest mass of the function, `log10 M [Msun]` at the simulation's `h` |
| `ShamTargetRedshiftMax` | not below the redshift of any output snapshot | Highest redshift the fit is used at |

The function is `phi(M) dM = exp(-M/M*) [phi1 (M/M*)^alpha1 + phi2 (M/M*)^alpha2] dM/M*`, cut at 120 `M*`. These are the domains the engine can integrate (`../../shared/sham_mass_function.h`). A slope is refused if `alpha + 1` is within 0.001 of 0 without being exactly 0, or within 0.001 of a negative integer.

## Log

One line at startup and two at each output snapshot, from the root task. Numbers have 17 significant digits, and `unavailable` stands for what does not exist.

- `SHAM setup`: the property with its exponent or epoch, the scatter and the target. `epoch_snapshot` is the snapshot chosen and `epoch_redshift` is that snapshot's redshift, not the run file's number.
- `SHAM floor`: the floor `vpeak` [km/s], fixed or found; the rows and those of them in the bin above a found floor that have enough particles (`bin_total`, `bin_good`); the rows and candidates of the snapshot; and the candidates per Mpc^3.
- `SHAM audit`: how many candidates have each status; `assignable_density`, the density the assignment reaches; `reconvolution_dex`, the largest error of the deconvolution; and `leakage_log_mass`, the mass above which haloes too low in rank to be given a mass would have added less than 5% through scatter. `z` is the snapshot's own redshift, also when the table is read at a fixed one.

## Failure Rules

The run stops, with every row of the snapshot left at its reset values, if a row has no galaxy or a value that cannot be ranked, if a `UniqueGalaxyID` is repeated, if no floor is found, or if a mass is too large to store. A failure on one task stops all of them.

## Notes

This directory holds the module's parameters and properties by name. `../../shared/sham_matching.h` checks the parameters and matches a snapshot, for any matched quantity, and the files it includes hold the method. `sham_halo_history` lists those shared sources in its `module_info.yaml`.

`_tests/test_unit_sham_match_stellar_mass.c` tests every refusal, the reset, each status, the log lines and the failures. `_tests/test_integration_sham_match_stellar_mass.py` runs the module on the committed micro-Uchuu fixture and compares every row with a calculation written from the definitions. The module runs on horizontal packages only, whose model tests the tiers do not register: run both with `make tests-snapshot-global-sham`.
