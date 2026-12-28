# `sage26rate_sample_disk_history`

Samples the star formation histories of the disc once per substep, directly after the rate phase and before every event.

## What Is Sampled

`S` and `M` are what `DiscStarsFormed` and `MetalsStellarMass` gained in the substep, since [`sage26rate_note_segment_start`](../sage26rate_note_segment_start/README.md) noted them: the mass locked in new stars and the metals in it. `dt` is the galaxy's own interval over the number of substeps, and `R` is `RecycleFraction`.

| History | Gains | In |
|---|---|---|
| `SfrDisk` | `S / ((1 - R) dt)`, the rate of all the stars formed | the substep's bin of ten |
| `SfrDiskColdGas`, `SfrDiskColdGasMetals` | the cold gas and its metals at the end of the rate phase | the same bin |
| `SFHMassDisk` | `S` | the column of the snapshot being evolved to |
| `MHMetalsDisk` | `M` | the same column |

[`sage26rate_finalize_sfr_histories`](../sage26rate_finalize_sfr_histories/README.md) averages the first three into the outputs `SfrDisk` and `SfrDiskZ` after the last substep. The bins and their arithmetic are in [`shared/sage_sfr_history.h`](../../shared/sage_sfr_history.h).

**`SfrDiskZ` and `SfrBulgeZ` depend on the number of substeps by definition.** Each is a mean of the metallicity of the gas at the moments it is sampled, and the substeps set those moments. `SfrDisk`, `SFHMassDisk` and `MHMetalsDisk` hold what formed, however the interval is divided.

A galaxy at the first snapshot of the list has no interval behind it and is not sampled.

## Processing Contract

- Supported mode: `process_by_galaxy`
- Required phase: a substep phase of its own, directly after the rate phase that holds `sage26rate_star_formation`, with `sage26rate_note_segment_start` alone in the phase directly before it, each once. `init()` refuses any other arrangement, a further entry of either module in `pre_timestep` or `post_timestep` included: an event in between would change the stars or the cold gas before the sample is taken, and a second sample would count stars again

## Properties

- Reads: `dT`, `SnapNum`, `DiscStarsFormed`, `MetalsStellarMass`, `SegmentStartDiscStars`, `SegmentStartMetalsStellarMass`, `ColdGas`, `MetalsColdGas`
- Writes: `SfrDiskBin0-9`, `SfrDiskColdGasBin0-9`, `SfrDiskColdGasMetalsBin0-9`, `SFHMassDisk`, `MHMetalsDisk`

## Parameters

- `RecycleFraction`, required, from 0 to below 1

## Differences from the Parent

- **The gas is sampled after the substep's stars formed**, not before.
- **`MHMetalsDisk` gains the metals that were locked**, from a gas whose metallicity changes as the stars form. `sage26` takes the metallicity before the step's stars for all of them.

## Tests

- `_tests/test_unit_sage26rate_disk_history.c`: three segments with stars in each against values worked out by hand, for a central and a satellite with an interval of its own; a galaxy without an interval; the refused placements.
- `../../shared/_tests/test_unit_sage_sfr_history.c`: the bins and the writes to them.
