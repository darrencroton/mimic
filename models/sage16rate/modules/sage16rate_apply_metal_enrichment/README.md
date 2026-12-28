# `sage16rate_apply_metal_enrichment`

Applies the instantaneous-recycling metal yield for stars formed in the disk this substep, then consumes (zeroes) `NewStellarMass`.

## Processing Contract

- Supported mode: `process_by_galaxy`
- Expected phase: `galaxy_physics`, after `sage16rate_apply_star_formation_supernova` and after the disk-instability chain (`sage16rate_disk_instability`, `sage16rate_quasar_mode`, `sage16rate_starburst_feedback`)
- Receives one galaxy at a time and uses the FoF central for the metal ejection destination

## Ordering

**Enforced at init (fails with ERROR if violated):**

1. `sage16rate_apply_star_formation_supernova` must precede this module in the same substep phase — the yield is keyed to the stellar mass committed by that apply step.
2. `sage16rate_starburst_feedback` (by-galaxy channel) must precede this module — SAGE adds the disk-SF yield after `check_disk_instability()`, so the burst must see pre-enrichment metallicity.

## Properties

- Reads: `Type`, `Mvir`, `HotGas` and `EjectedGas` (FoF central), `ColdGas`, `MetalsColdGas`, `NewStellarMass`
- Writes: `MetalsColdGas`, `MetalsHotGas` and `MetalsEjectedGas` (FoF central), `NewStellarMass` (zeroed after consuming)
- Changes the conserved total `metals`, because the yield is new metal

## Parameters

| Parameter | Description |
|-----------|-------------|
| `Yield` | Metal yield per unit stellar mass formed |
| `FracZleaveDisk` | Fraction of newly produced metals ejected directly to the hot halo |

## Notes

The metal split uses `f_Z = FracZleaveDisk * exp(-Mvir_central / 30)` (Krumholz & Dekel 2011 Eq. 22): if `ColdGas > 1e-8`, `MetalsColdGas += Yield * (1 - f_Z) * stars` and the central's `MetalsHotGas += Yield * f_Z * stars`; otherwise the full yield goes to the central's hot halo. Each share is limited to what the gas can carry, as below. The starburst channel applies its own yield inside the burst kernel (`shared/sage_starburst_physics.h`); this module only handles the quiescent disk-SF yield.

## Differences from the Parent

- **The yield needs a carrier.** New metals are put only where there is metal-free gas to carry them, by the rule of a burst (`sage16rate_starburst_feedback`), so the yield never raises the metals of a reservoir above its gas. It goes first to the reservoirs and in the shares given above; what they cannot carry goes to the central's ejected gas, and what still finds no carrier is not made. The parent adds the yield without looking at the gas, and so can put it in hot gas that supernovae have emptied.

## References

- SAGE: `model_starformation_and_feedback.c` lines 93–102
- Croton et al. (2006, 2016)
