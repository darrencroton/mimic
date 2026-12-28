# `sage26rate_apply_metal_enrichment`

Applies the instantaneous-recycling metal yield of the stars formed in the disk this substep, then consumes (zeroes) `NewStellarMass`. It runs after the disk-instability chain, as SAGE26 orders it, so an instability burst sees the cold gas's metallicity before enrichment.

## Physics

A fraction `f_Z = FracZleaveDisk * exp(-Mvir_central / 30)` of the new metals escapes the disk (Krumholz & Dekel 2011, Eq. 22), with `Mvir_central` the FoF central's virial mass in 1e10 Msun/h. If `ColdGas > 1e-8`, `MetalsColdGas` gains `Yield * (1 - f_Z) * NewStellarMass` and the escaping `Yield * f_Z * NewStellarMass` goes to the FoF central; otherwise the whole yield goes to the central. The central's destination is `MetalsCGMgas` when its `Regime` is 0 and `MetalsHotGas` otherwise (`shared/sage_cgm_routing.h`). Each of these reservoirs takes new metals only as far as its metal-free gas can carry them. What they cannot carry goes to the central's `MetalsEjectedGas`, under the same limit, and what still finds no carrier is not made. Starbursts apply their own yield inside the burst transaction (`shared/sage_starburst_physics.h`); this module handles only the quiescent disk yield (Croton et al. 2006, 2016). A feedback-free-burst row (`FFBRegime` 1) gets its yield from `sage26rate_ffb_star_formation`, not here.

## Processing Contract

- Supported mode: `process_by_galaxy`
- Expected phase: `galaxy_physics`, after `sage26rate_apply_star_formation_supernova` and the disk-instability chain (`sage26rate_disk_instability`, `sage26rate_quasar_mode`, `sage26rate_starburst_feedback`)
- Receives one galaxy at a time and uses the FoF central as the destination of the escaping metals
- A feedback-free-burst row (`FFBRegime` 1) is skipped and nothing on it is written, `NewStellarMass` included: `sage26rate_ffb_star_formation` applies that row's yield
- With no FoF central galaxy in the workspace the module writes nothing
- In the core's first-snapshot boundary state (stored `SnapNum` negative, `dT` not positive) the module writes nothing

## Ordering

**Enforced at init (fails with ERROR if violated):**

1. When `sage26rate_apply_star_formation_supernova` is configured, it must precede this module as `process_by_galaxy` in the same substep phase — the yield is keyed to the stars that step commits.
2. When `sage26rate_starburst_feedback` is configured as `process_by_galaxy` in a substep phase, it must precede this module in that phase — the burst must see the pre-enrichment metallicity.

**Not refused:** `sage26rate_apply_star_formation_supernova` absent (nothing then writes `NewStellarMass`, so no metals are added); the positions of `sage26rate_disk_instability` and `sage26rate_quasar_mode`.

## Properties

- Reads: `FFBRegime`, `SnapNum` and `dT` (the boundary state's check only), `Type`, `ColdGas`, `MetalsColdGas`, `NewStellarMass`, and the FoF central's `Mvir`, `Regime`, `HotGas` and `MetalsHotGas` or `CGMgas` and `MetalsCGMgas`, `EjectedGas` and `MetalsEjectedGas`
- Writes: `MetalsColdGas`, the FoF central's `MetalsHotGas` or `MetalsCGMgas` and `MetalsEjectedGas`, `NewStellarMass` (zeroed after use)

## Parameters

- `Yield`: metal mass produced per unit stellar mass formed; required, within [0, 1]; the run files hold 0.025.
- `FracZleaveDisk`: the maximum fraction of new metals ejected straight to the central's halo; required, within [0, 1]; the run files hold 0.0, so every new metal is offered to the cold gas while it exceeds the threshold.

## Differences from the Parent

- **The yield needs a carrier.** `sage26` adds the yield without looking at the gas, and so can put it in hot-phase gas that feedback has just emptied, which leaves metals with no gas, or raise the metals of a little cold gas above the gas itself. Here a reservoir's metals never end above its gas.

## Tests

- `_tests/test_unit_sage26rate_apply_metal_enrichment.c`: the yield offered to gas with room for all, for part and for none of it, in the cold gas, the central's selected gas and its ejected gas, for a central of either `Regime`.
