# `sage16rate_apply_star_formation_supernova`

Applies star-formation and supernova transport fields to the persistent galaxy reservoirs. This is an infrastructure commit step, not a swappable star-formation or feedback prescription.

## Processing Contract

- Supported mode: `process_by_galaxy`
- Expected phase: `galaxy_physics`, after `sage16rate_calculate_star_formation` and usually after `sage16rate_calculate_supernova_feedback`
- Receives one galaxy at a time and uses the FoF central for feedback reservoir transfers

## Ordering

**Enforced at init (fails with ERROR if violated):**

1. `sage16rate_calculate_star_formation` must precede this module in the same substep phase (when configured) — applying at end-of-substep without an up-to-date `NewStellarMass` commits stale values from the previous substep.
2. `sage16rate_calculate_supernova_feedback` must precede this module in the same substep phase (when configured) — same stale-value risk for `SupernovaReheatedMass` and `SupernovaEjectedMass`.

**Advisory (emits WARNING if violated):**

- Neither `sage16rate_calculate_star_formation` nor `sage16rate_calculate_supernova_feedback` is configured — all SF/SN transport fields will be zero; likely a configuration mistake.
- `sage16rate_apply_metal_enrichment` is not configured when SF is active — the disk-SF metal yield will not be applied (SAGE parity loss; metals will be under-produced).

## Cold-gas cap

When `sage16rate_calculate_supernova_feedback` is configured it renormalises star formation and reheated mass together so that their sum does not exceed the cold gas, as SAGE does, and this module applies its result unchanged. When the calculator is left out, nothing else limits star formation, so this module caps `NewStellarMass` at `ColdGas` before applying it and writes the capped value back for `sage16rate_apply_metal_enrichment`; this is SAGE's renormalisation with no reheated mass (`sage-model/src/model_starformation_and_feedback.c:50-54`). The shipped run files configure the calculator.

## Properties

- Reads: `dT`, `Mvir`, `ColdGas`, `MetalsColdGas`, `HotGas`, `MetalsHotGas`, `NewStellarMass`, `SupernovaReheatedMass`, `SupernovaEjectedMass` (`HotGas`/`MetalsHotGas` are read on the FoF central for reheat/eject reservoir transfers)
- Writes: `ColdGas`, `MetalsColdGas`, `StellarMass`, `MetalsStellarMass`, `HotGas`, `MetalsHotGas`, `EjectedGas`, `MetalsEjectedGas`, `StarFormationRate`, `SupernovaOutflowRate`, and `NewStellarMass` (capped at `ColdGas` when `sage16rate_calculate_supernova_feedback` is absent)

## Parameters

- `RecycleFraction`

## Notes

This module consumes transport fields and should remain after the modules that calculate them. Disabling it means calculated star formation or feedback budgets are not committed to galaxy reservoirs. `Yield` and `FracZleaveDisk` belong to `sage16rate_apply_metal_enrichment`, which applies the disk-SF metal yield in a separate step after the disk-instability chain.

## Differences from the Parent

- **No rounding residue.** Gas that leaves a reservoir entirely, by star formation, reheating or ejection, takes all of its metals with it when they are within the gas. The parent subtracts the metals' share, which can round to a small mass of either sign where no gas is left.
