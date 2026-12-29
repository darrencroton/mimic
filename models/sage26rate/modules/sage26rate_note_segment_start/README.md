# `sage26rate_note_segment_start`

Notes two values of a galaxy directly before the rate phase, so that [`sage26rate_sample_disk_history`](../sage26rate_sample_disk_history/README.md) can tell directly after it what the substep added:

    SegmentStartDiscStars         = DiscStarsFormed
    SegmentStartMetalsStellarMass = MetalsStellarMass

`DiscStarsFormed` runs on through a snapshot, and `MetalsStellarMass` through the galaxy's life, so neither gives a substep's share by itself.

## Processing Contract

- Supported mode: `process_by_galaxy`
- Required phase: a substep phase of its own, directly before the rate phase. In a run with `sage26rate_cooling`, the first entry of [`sage26rate_remember_heating`](../sage26rate_remember_heating/README.md) stands directly before that. `init()` refuses to start without `sage26rate_sample_disk_history`, which checks where both modules stand

## Properties

- Reads: `DiscStarsFormed`, `MetalsStellarMass`
- Writes: `SegmentStartDiscStars`, `SegmentStartMetalsStellarMass`

## Parameters

None.

## Tests

- `../sage26rate_sample_disk_history/_tests/test_unit_sage26rate_disk_history.c`: the two modules together.
