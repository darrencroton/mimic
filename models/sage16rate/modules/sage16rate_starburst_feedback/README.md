# `sage16rate_starburst_feedback`

Applies collisional starburst physics from disk-instability triggers and merger events, including associated feedback and reservoir updates.

## Processing Contract

- Supported modes: `process_by_galaxy`, `process_per_event`
- `process_by_galaxy` path consumes disk-instability triggers in `disk_instability`
- `process_per_event` path consumes merger events in `satellite_mergers`

## Properties

- Reads: `Type`, `HaloNr`, `SnapNum`, `dT`, `Mvir`, `Vvir`, `ColdGas`, `MetalsColdGas`, `StellarMass`, `BulgeMass`, `HotGas`, `EjectedGas`, `BlackHoleMass`, `DiskScaleRadius`, `UnstableDiskGasFraction`
- Writes: `ColdGas`, `MetalsColdGas`, `StellarMass`, `MetalsStellarMass`, `BulgeMass`, `MetalsBulgeMass`, `HotGas`, `MetalsHotGas`, `EjectedGas`, `MetalsEjectedGas`, `StarFormationRate`, `SupernovaOutflowRate`

## Parameters

- `FeedbackReheatingEpsilon`
- `FeedbackEjectionEfficiency`
- `RecycleFraction`
- `Yield`
- `FracZleaveDisk`
- `StarFormingDiskFactor`
- `BlackHoleGrowthRate`
- `QuasarModeEfficiency`
- `ThresholdMajorMerger`

## Ordering

**Enforced at init by event subscription validation (fails with ERROR if violated):**

1. When used as `process_per_event`, `sage16rate_resolve_mergers_and_disruption` must be configured as `process_full_halo` in the same substep phase — it is the only producer of `merger` events that this module consumes.

**Advisory (emits WARNING if violated):**

- `process_by_galaxy` mode: `sage16rate_disk_instability` should precede this module in the same substep phase — without it, `UnstableDiskGasFraction` is zero and the disk-instability starburst channel fires on no galaxies.
- `process_per_event` mode (when the post-merger disk-instability recheck is active): `sage16rate_quasar_mode` as `process_per_event` is recommended in the same substep phase to reproduce SAGE's ordering of BH growth and quasar winds before the burst.

## Events

Consumes `merger` events from `sage16rate_resolve_mergers_and_disruption`.

## Differences from the Parent

- **The yield needs a carrier.** New metals are put only where there is metal-free gas to carry them, so a burst never raises the metals of a reservoir above its gas. The yield goes first to the reservoirs the parent names: shared between the galaxy's cold gas and the central's hot gas in a minor burst that leaves more than 1e-8 of cold gas (1e10 Msun/h, `SAGE_COLD_GAS_YIELD_THRESHOLD`), and all to the central's hot gas otherwise. What they cannot carry goes to the central's ejected gas, where the burst has just sent the hot gas, and what still finds no carrier is not made. The parent adds the yield without looking at the gas, and so can put it in hot gas that the same burst has emptied.
- **The quasar wind of the recheck has no switch.** The disk instability that follows a minor merger grows the black hole whenever `sage16rate_quasar_mode` consumes the merger event. The parent has a parameter that turns this off.
- **No negative residue.** Gas that leaves a reservoir entirely takes all of the metals with it when they are within the gas (metals beyond the gas stay behind, as in the parent), and a subtraction that rounds below zero leaves zero. The parent keeps what rounding leaves, which can be a small negative mass.
