# `sage26rate_apply_infall`

Adds the snapshot's infall budget, prepared by `sage26rate_prepare_infall_budget`, to the FoF central in equal shares over the substeps, or at the simulation's first snapshot all at once. The share goes to the central's hot reservoir, or with a central in the CGM regime (`Regime` 0) to its CGM reservoir; a negative share (net mass loss) is taken from the ejected reservoir first.

## Physics

This implements SAGE26's `add_infall_to_hot`.

The module reads the FoF central's interval, its `dT` (`shared/time_parity.h`). When it is positive, each substep adds the share `InfallingGas / num_substeps`. At the core's first-snapshot boundary state (stored `SnapNum` below 0 with `dT` not positive) the whole `InfallingGas` is added once, on the first substep, and the later substeps add nothing, as SAGE26 adds the whole infall once to a group with no interval to evolve over. Any other non-positive `dT` makes `process()` fail with an error naming the halo, its `SnapNum` and its `dT`.

A negative share is taken first from `EjectedGas`, and what the ejected gas cannot supply from the selected reservoir; what neither can supply is dropped. Gas leaves a reservoir with its share of the metals, all of them when it leaves entirely (`mimic_remove_gas`, `shared/metallicity.h`). A positive share adds pristine gas and no metals. The reservoir not selected is untouched.

## Processing Contract

- Supported mode: `process_full_halo`
- Expected phase: `galaxy_physics`, after `sage26rate_prepare_infall_budget`
- Receives the full FoF workspace and acts on the FoF central only

## Ordering

**Enforced at init (fails with ERROR if violated):**

1. `sage26rate_prepare_infall_budget` must be in `pre_timestep` as `process_full_halo` — without it `InfallingGas` keeps its per-snapshot reset value 0 and no gas is added.

**Not refused:** this module's own position or a second entry (only the budget's placement is checked); a run without `sage26rate_determine_regime`, in which the central's `Regime` keeps its creation value -1 and every share goes to the hot reservoir (`sage26rate_regime_aware_cooling` refuses such a run).

## Properties

- Reads: `HaloNr`, `SnapNum`, `Type`, `dT` (the FoF central's), `InfallingGas`, `HotGas`, `MetalsHotGas`, `EjectedGas`, `MetalsEjectedGas`, `CGMgas`, `MetalsCGMgas`, `Regime`; `Mvir` in log messages only
- Writes: `HotGas` and `MetalsHotGas`, or (`Regime` 0) `CGMgas` and `MetalsCGMgas`; `EjectedGas`, `MetalsEjectedGas`

## Parameters

None.

## Notes

`InfallingGas` is a snapshot-scoped transport property prepared before the substeps. Keep this module before cooling so the new hot gas can cool in the same substep.

## Differences from the Parent

- **An emptied reservoir keeps no metals.** `sage26` removes metals at the reservoir's metallicity, so a loss equal to a reservoir's gas can leave what the subtraction rounds to, metals with no gas. Here gas that leaves entirely takes all of its metals, and a subtraction that rounds below zero leaves zero.

## Tests

- `_tests/test_unit_sage26rate_apply_infall.c`: a gain and losses smaller than, equal to and larger than the ejected gas and both reservoirs, for a central of either `Regime`, with metals a plain subtraction would leave behind.
