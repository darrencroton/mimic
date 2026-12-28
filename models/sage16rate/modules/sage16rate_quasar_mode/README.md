# `sage16rate_quasar_mode`

Models black-hole growth and quasar-mode feedback from disk-instability triggers and merger events.

## Processing Contract

- Supported modes: `process_by_galaxy`, `process_per_event`
- `process_by_galaxy` path consumes disk-instability triggers in `disk_instability`
- `process_per_event` path consumes merger events in `satellite_mergers`

## Properties

- Reads: `ColdGas`, `MetalsColdGas`, `HotGas`, `MetalsHotGas`, `EjectedGas`, `MetalsEjectedGas`, `UnstableDiskGasFraction`, `Vvir`
- Writes: `BlackHoleMass`, `QuasarModeBHaccretionMass`, `ColdGas`, `MetalsColdGas`, `HotGas`, `MetalsHotGas`, `EjectedGas`, `MetalsEjectedGas`

## Parameters

- `BlackHoleGrowthRate`
- `QuasarModeEfficiency`

## Ordering

**Enforced at init by event subscription validation (fails with ERROR if violated):**

1. When used as `process_per_event`, `sage16rate_resolve_mergers_and_disruption` must be configured as `process_full_halo` in the same substep phase — it is the only producer of `merger` events that this module consumes.
2. When used as `process_by_galaxy` with `sage16rate_disk_instability` configured, that module must precede this one in the same substep phase (checked by `sage16rate_disk_instability`'s `init()`), so the instability trigger read here is this substep's.

## Events

Consumes `merger` events from `sage16rate_resolve_mergers_and_disruption`.

## Differences from the Parent

- **No switch.** Wherever this module is configured, black-hole growth and its wind act: on a disk instability (`process_by_galaxy`), on a merger (`process_per_event`), and on the disk instability that follows a minor merger, which `sage16rate_starburst_feedback` runs when this module consumes the merger event. The parent has a parameter that turns all three off.
- **No negative residue.** Cold gas that is accreted entirely takes all of the metals with it when they are within the gas (metals beyond the gas stay behind, as in the parent), and a subtraction that rounds below zero leaves zero. The parent subtracts the metallicity times the accreted gas and keeps what rounding leaves, which can be a small negative mass.

Metals that fall into the black hole leave the galaxy's metal budget, because a black hole has no metal tracer; the parent does the same.
