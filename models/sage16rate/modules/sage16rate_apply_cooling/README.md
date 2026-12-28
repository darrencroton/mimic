# `sage16rate_apply_cooling`

Commits the cooling budget calculated earlier in `galaxy_physics` by transferring `CoolingGas` from the hot reservoir to the cold reservoir and accumulating cooling energy diagnostics.

## Processing Contract

- Supported mode: `process_by_galaxy`
- Expected phase: `galaxy_physics`, after `sage16rate_calculate_cooling_budget` and any cooling modifiers such as `sage16rate_radio_mode_heating`
- Receives one galaxy at a time; skips invalid galaxies according to the module implementation

## Ordering

**Enforced at init (fails with ERROR if violated):**

1. `sage16rate_calculate_cooling_budget` must precede this module in the same substep phase — `CoolingGas` will be zero without it and no gas is transferred.

## Properties

- Reads: `Type`, `dT`, `Vvir`, `HotGas`, `MetalsHotGas`, `CoolingGas`
- Writes: `HotGas`, `MetalsHotGas`, `ColdGas`, `MetalsColdGas`, `Cooling`

## Parameters

None.

## Notes

`CoolingGas` is a transport property. If no upstream module sets it, this module has no gas budget to apply.

## Differences from the Parent

- **No negative residue.** Cooling nearly all of the hot gas can round its metals to a small negative mass, which this module sets to zero.
