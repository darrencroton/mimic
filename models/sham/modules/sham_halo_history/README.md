# `sham_halo_history`

Measures the halo history of every branch once per snapshot: its highest velocity and mass, the peak mass as it stood at each snapshot, when it was first resolved, its velocities at the mass peak, whether it was ever a satellite, and the sum of the smaller of the two peak masses in each major merger. It matches no galaxy to a halo.

A *branch* is one galaxy followed along its tree. It is *observed* at a snapshot where its row is a halo of the catalogue (`Type` 0 or 1).

## Processing Contract

- Supported mode: `process_full_halo`, once in `modules.pre_timestep`, under the vertical or the horizontal driver
- Expects the full workspace of the current FoF group, with a galaxy on every halo (`model.seed_all_subhalos: true`)
- Checks every row before it writes any, then updates every observed branch, then records the mergers of the branches lost since the last snapshot
- Leaves `Type` alone: the survival module listed after it decides what happens to a lost branch's row

## Ordering

**Enforced at init (the run is refused with an ERROR).** The rule is stated in `../../shared/sham_pipeline.h` and checked by `sham_check_pipeline_order()`, which every survival module calls too. Each refusal starts with `SHAM pipeline order:` and names the module:

1. `sham_halo_history` must be listed exactly once in `modules.pre_timestep` and in no other phase: a second call in one step would count every merger twice.
2. Exactly one survival module (such as [`sham_retire_orphans`](../sham_retire_orphans/README.md)) must be listed, exactly once, in `modules.pre_timestep`, after `sham_halo_history`, and in no other phase.

Listed under `modules.post_snapshot`, the module is refused by the core first, because it does not support `process_snapshot`.

## Properties

- Reads: `SnapNum`, `Type`, `CentralHalo`, `UniqueGalaxyID`, `Len`, `Mvir`, `Vvir`, `Vmax`, and its own properties
- Writes the ten properties below, all of them output

| Property | Type, units | Meaning | Unset |
|---|---|---|---|
| `ShamVpeak` | float, km/s | Highest `Vmax` of the branch | 0 |
| `ShamMpeak` | float, 1e10 Msun/h | Highest mass of the branch | 0 |
| `ShamMpeakHistory` | one float per snapshot, 1e10 Msun/h | Element `s` is `ShamMpeak` as it stood at snapshot `s`, if the branch was observed there; -1 at every other snapshot (before the branch began, skipped by its tree, or later than the row's own snapshot) | -1 |
| `ShamNpeak` | int, particles | Highest `Len` of the branch | 0 |
| `ShamSnapResolved` | int | First observed snapshot at which `ShamNpeak` reached `ShamHistoryMinParticles` | -1 |
| `ShamVmaxAtMpeak` | float, km/s | `Vmax` at the first snapshot of the peak mass | 0 |
| `ShamVvirAtMpeak` | double, km/s | `Vvir` at the first snapshot of the peak mass | 0 |
| `ShamWasSatellite` | int | 1 once the branch has been `Type` 1 at an observed snapshot, the present one included; it never returns to 0 | 0 |
| `ShamMajorMergerMass` | double, 1e10 Msun/h | Sum over the branch's major mergers of the smaller of the two masses compared | 0 |
| `ShamUnmeasuredMergers` | int | Mergers into the branch whose mass ratio could not be measured | 0 |

**Mass** is the row's `Mvir`, rounded to `float` before it is compared or stored. The core sets `Mvir` to the catalogue's halo mass for a FoF central, unless that is negative, and to `Len` times the particle mass otherwise (`get_virial_mass()` in `src/core/virial.c`). What the catalogue's mass and `Len` are differs between simulations; each `simulations/<name>/README.md` says.

**The peak** is the first snapshot at which the branch reached its highest mass: a later, equal mass does not move it. A branch's first observed snapshot is its peak so far even if its mass is zero.

## Mergers

A branch is lost when its halo has a descendant but is not that halo's main progenitor. The core then hands its row on as `Type` 2, attached to the descendant. (A halo with no descendant ends without a merger, and nothing is recorded.) The merger is recorded there, on the main branch: the `Type` 0 or 1 row that `CentralHalo` points to.

- **Counted once.** A row counts as newly lost only if its history has an entry at the snapshot it was inherited from, so a row that a survival module keeps as `Type` 2 is not counted again.
- **The masses compared** are the lost branch's `ShamMpeak` and the main branch's running peak at the snapshot of the lost branch's peak (both defined under [Reading the history](#reading-the-history)). They are not taken when the lost branch disappears: by then it has been stripped and its host has grown.
- **Major** means that the smaller mass over the larger is at least `ShamMajorMergerRatio` less 1e-6. The allowance keeps a merger exactly at the threshold from being lost to the rounding of the stored masses.
- **A major merger adds the smaller of the two masses** to the main branch's `ShamMajorMergerMass`. The lost branch's own `ShamMajorMergerMass` is not passed on. A measured merger that is not major leaves no trace.
- **Unmeasured.** If the main branch was not yet observed at the snapshot of the lost branch's peak, or one of the two masses is zero, the merger adds nothing to the mass and one to `ShamUnmeasuredMergers`.
- **No particle cut** applies to a merger. `ShamHistoryMinParticles` only sets `ShamSnapResolved`.

The mergers of one snapshot are totalled before they are added to a branch's sum, so the order of the rows can change only the last bits of the total, and only when three or more major mergers reach one branch in one snapshot.

## Reading the History

`../../shared/sham_history.h` defines these quantities, and `sham_history.c` computes them with the C standard library alone, so an analysis can compile the file or repeat its few lines. An entry below zero means only that the branch was not observed; step over it and never read it as a mass.

- **Early mass** at snapshot `s` is the running peak there: the entry of the last observed snapshot at or before `s`. A branch with no such entry had not begun. It had reached `ShamHistoryMinParticles` by then if `ShamSnapResolved` is between 0 and `s`.
- **The epoch of the peak** is the first observed snapshot whose entry equals the last observed entry.
- **Formation redshift** is the redshift at which the history first reached half its last observed entry. An entry of exactly half gives its own snapshot's redshift. Otherwise redshift is linear in log mass between the last observed entry below half and the first at or above it. It is unresolved if the branch was never observed, if its last entry is zero, if its first observed entry is already above half, or if the entry below half is zero.

### Counting a surviving satellite at an output snapshot

A satellite that is still a halo has not merged, so `ShamMajorMergerMass` does not include it. The output alone lets an analysis estimate its contribution to the current FoF central at this snapshot. It does not establish when or into which host the satellite first fell. Join the satellite (`Type` 1) to its FoF central, the row of the same snapshot whose `UniqueGalaxyID` is the satellite's `UniqueCentralGalaxyID`. Then apply the merger rule above to the two rows' `ShamMpeakHistory`: the satellite's `ShamMpeak` against the central's running peak at the snapshot of the satellite's peak, with the same ratio, allowance and unmeasured case. This calculation needs no `infall*` properties. They start at -1 for a satellite-born galaxy and are set if it subsequently passes from central to satellite.

This credits the FoF central. If the satellite is lost later, the module credits the halo it actually merges into, which can be another satellite.

## Parameters

Both are required in `modules.parameters`.

| Parameter | Domain | Meaning |
|---|---|---|
| `ShamHistoryMinParticles` | integer, at least 1 | Particle count at which a branch counts as resolved |
| `ShamMajorMergerRatio` | `(0, 1]` | Smallest smaller-over-larger mass ratio of a major merger |

The shipped run files use 100 and 0.25.

## Failure Rules

**At startup**, besides the order rule, the run is refused if:

- `model.seed_all_subhalos` is not `true`: a halo that first appears as a satellite would have no galaxy to carry its history;
- the run's snapshot list has more entries than `ShamMpeakHistory` has elements (the snapshot count of the simulation package the executable was built for). The core makes the same check first, so its message is the one a run shows;
- a parameter is missing, malformed or outside its domain.

**While running**, a FoF group fails, with nothing written for it, if a row has a `Type` outside 0 to 3, or if a row of `Type` 0 to 2 has no galaxy, a negative or non-finite `Vmax`, `Vvir` or `Mvir`, an `Mvir` above the largest `float`, a negative or non-finite `ShamVpeak` or `ShamMpeak`, or is newly lost with a `CentralHalo` that is not a `Type` 0 or 1 row. The message gives the `UniqueGalaxyID`.

## Notes

`module_info.yaml` lists the package's shared C sources. List each only here because the unit-test runner links every listed file.

`_tests/test_unit_sham_halo_history.c` checks each rule on hand-made workspaces and `_tests/test_unit_sham_history.c` the shared functions. The package's `modules/_tests/test_integration_sham_history_pipeline.py` runs the module through Mimic under both drivers against a table worked out by hand.
