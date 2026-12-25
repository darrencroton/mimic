# `sham_match_black_hole_mass`

Gives the haloes and subhaloes of each output snapshot a black hole mass by abundance matching. It works as [`sham_match_stellar_mass`](../sham_match_stellar_mass/README.md) does, through the same shared code, with a target, a rank property and a scatter of its own. It adds one step: the order of the black holes may be correlated with the order of the rank property instead of equal to it.

This page describes what is the black hole mass's own. The population, the floor, the rank properties, the target table and the failure rules are described on that module's page and are the same here.

## Processing Contract

- Supported mode: `process_snapshot`, once in `modules.post_snapshot`, so only under the horizontal driver and only with `input.forest_chunks: 1`
- Runs across MPI tasks (`snapshot_distribution: collective`): ranks, counts and the floor are those of the whole snapshot
- At every snapshot, first resets its own properties on every row. At an output snapshot it then matches; at any other it does nothing more
- Does not need `sham_match_stellar_mass`, and neither module's results depend on whether the other runs

## Ordering

**Enforced at init (the run is refused with an ERROR)** by `sham_check_matching_order()` of `../../shared/sham_pipeline.h`:

1. `modules.pre_timestep` must hold [`sham_halo_history`](../sham_halo_history/README.md) and one survival module, as that module's order rule says.
2. The module may be listed once in `modules.post_snapshot` and in no other phase.
3. If `sham_match_stellar_mass` is listed too, it must come first, because the pairs line of the log reads the statuses it leaves.

## Properties

- Reads: `Type`, `UniqueGalaxyID`, `ShamVpeak`, the property it ranks on, `ShamNpeak` when the floor is found, and `StellarMassStatus` for the pairs line alone
- Writes, both of them output:

| Property | Type, units | Meaning | Reset value |
|---|---|---|---|
| `BlackHoleMass` | float, 1e10 Msun/h | The assigned mass | 0 |
| `BlackHoleMassStatus` | int | 1 assigned, 0 not in the catalogue, -1 rank property unresolved, -2 resolved, but the intrinsic mass function holds too few objects to reach this rank, -3 not matched | -3 |

## Parameters

`ShamSeed`, `ShamPersistentScatter` and the floor (`ShamMinVpeak`, or `ShamCompletenessFraction` with `ShamMinParticles`) are shared: a run file gives them once, for both modules.

A parameter is refused at startup if it is outside its domain, missing where it is needed, or given where it is not read.

| Parameter | Domain | Meaning |
|---|---|---|
| `ShamBlackHoleMassProperty` | a name of the rank property table; required | The property ranked on, highest first |
| `ShamBlackHoleMassAlpha` | finite; with `valpha` alone | The exponent `alpha` |
| `ShamBlackHoleMassEpoch` | redshift, 0 or more; with `mass_at_epoch` alone | The epoch. The snapshot nearest in redshift is used, the earlier of two equally near, and the `SHAM setup` line names it. It may not come after an output snapshot |
| `ShamBlackHoleMassRhoS` | from -1 to 1; required | Rank correlation of the black hole order with the order of the property, below |
| `ShamBlackHoleMassScatter` | 0, or from 0.001 to 1; required | Width in dex of a Gaussian in log mass at a fixed rank |
| `ShamBlackHoleMassTargetTable` | path, from the directory Mimic runs in | A table of the black hole mass function |
| `ShamBlackHoleMassTargetRedshift` | `snapshot`, or a redshift inside the table; required with a table | The redshift the table is read at |

In place of a table, the target may be a double Schechter function, given by all eight of `ShamBlackHoleTargetLogMstar`, `ShamBlackHoleTargetPhi1`, `ShamBlackHoleTargetAlpha1`, `ShamBlackHoleTargetPhi2`, `ShamBlackHoleTargetAlpha2`, `ShamBlackHoleTargetHubble`, `ShamBlackHoleTargetLogMassFloor` and `ShamBlackHoleTargetRedshiftMax`. Their domains and meanings are those of the stellar module's parameters of the same endings.

### The coupling

`ShamBlackHoleMassRhoS` is the Spearman correlation between the final order of the rows and their order in `ShamBlackHoleMassProperty`, in the population the new order is drawn from. The correlation measured in one catalogue of finite size scatters around it; only 1 and -1 are exact. It acts before the scatter in mass and before any row is found to be beyond the target.

- 1 keeps the order of the property, exactly. Any other value is refused with a property that can be unresolved (`valpha`, `mass_at_epoch`, `major_merger_mass`, `formation_redshift`), because only 1 keeps the unresolved rows last.
- -1 reverses it, exactly.
- Any value between draws a new order from a Gaussian copula. `../../shared/sham_ranking.h` defines it.

The correlation is with the rank property and not with the stellar mass. Give both modules the same property, with the same exponent or epoch, and it is also the correlation with the order the stellar module uses: rows with equal values are then in the same order for both. With a correlation of 1 and no scatter, the two masses put the rows in the same order.

`ShamPersistentScatter: 1` gives a branch the same deviate of the scatter in mass at every snapshot, for each quantity its own. The noise of the coupling is always drawn afresh at each snapshot.

## Log

The `SHAM setup`, `SHAM floor` and `SHAM audit` lines are the stellar module's, with `quantity=black_hole_mass`. `rho_s` in the setup line is `ShamBlackHoleMassRhoS`, not a correlation measured in the catalogue. When the run lists both modules, one more line follows at each output snapshot:

- `SHAM audit pairs`: `black_holes_without_stellar_mass`, the number of rows that were assigned a black hole mass (`BlackHoleMassStatus` 1) but no stellar mass (`StellarMassStatus` not 1). It is above zero exactly when some assigned black hole is in a row without an assigned stellar mass. The two properties, their unresolved rows, the coupling and the lengths of the two targets all decide which rows those are; a black hole target with more objects than the stellar one is not enough by itself.

## Notes

This directory holds the module's parameters and properties by name and the pairs count. `../../shared/sham_matching.h` checks the parameters and matches a snapshot, for any matched quantity. `sham_halo_history` lists the shared sources in its `module_info.yaml`.

`_tests/test_unit_sham_match_black_hole_mass.c` tests the startup, the reset, the coupling and the pairs count. `_tests/test_integration_sham_match_black_hole_mass.py` runs every combination of the two modules on the committed micro-Uchuu fixture and compares each row with a calculation written from the definitions. The module runs on horizontal packages only, whose model tests the tiers do not register: run both with `make tests-snapshot-global-sham`.
