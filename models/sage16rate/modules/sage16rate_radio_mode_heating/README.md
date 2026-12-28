# `sage16rate_radio_mode_heating`

Suppresses cooling through AGN radio-mode heating. The black hole accretes hot gas at the Bondi-Hoyle rate, limited by the Eddington rate. The parent `sage16` offers this as one of three accretion recipes; it is the one its run files select.

## Processing Contract

- Supported mode: `process_by_galaxy`
- Expected phase: `galaxy_physics`, after `sage16rate_calculate_cooling_budget` and before `sage16rate_apply_cooling`
- Receives one galaxy at a time

## Properties

- Reads: `Type`, `HaloNr`, `SnapNum`, `dT`, `Vvir`, `CoolingGas`, `BlackHoleMass`, `HotGas`, `MetalsHotGas`, `CoolingLambda`, `Rheat`, `Rcool`
- Writes: `CoolingGas`, `BlackHoleMass`, `HotGas`, `MetalsHotGas`, `Rheat`, `Heating`

## Parameters

- `RadioModeEfficiency`

## Ordering

**Enforced at init (fails with ERROR if violated), each only when the partner is configured:**

1. `sage16rate_calculate_cooling_budget` must precede this module (both `process_by_galaxy`) in the same substep phase, so `CoolingGas`, `CoolingLambda`, `Rcool`, and the previous `Rheat` hold this substep's values.
2. This module must precede `sage16rate_apply_cooling` in the same substep phase, so the apply step commits the suppressed cooling budget rather than the raw cooling budget.

## Notes

`CoolingGas` remains a transport budget after this module. The metals that fall into the black hole with the gas leave the galaxy, because the black hole has no metal tracer, so this module changes the conserved total `metals`.

## Differences from the Parent

- **No rounding residue.** If accretion takes all the hot gas, all of its metals go with it. The parent subtracts the metals' share, which can round to a small mass of either sign where no gas is left.
