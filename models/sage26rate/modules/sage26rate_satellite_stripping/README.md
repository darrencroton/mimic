# `sage26rate_satellite_stripping`

Strips excess gas from Type 1 satellites and transfers it to the FoF central, following SAGE26's `strip_from_satellite`, from and to the reservoir each galaxy's regime selects.

## Physics

Every live Type 1 satellite is called, whatever its gas. Each substep it gives `excess * (1 - exp(-dt / t_strip))` of gas to the central when that is positive, where `excess = baryons - HaloBaryonFraction * Mvir`, `HaloBaryonFraction` is the satellite's own (from `sage26rate_reionization`, used even when zero) and `baryons` is the sum of its stars, cold, hot, CGM, ejected, black-hole and ICS mass. A satellite keeps its CGM (`sage26rate_prepare_infall_budget`), so that term counts. Cold gas a satellite lost to ram pressure earlier in the same substep (`sage26rate_ram_pressure_stripping`, placed before this module) joins its CGM or hot gas, the reservoir this module strips from, so it can be passed to the central in the same substep (it was already counted in `baryons` as cold gas). The stripped gas is capped at the source reservoir and takes its share of the source's metals with it, and the central is credited exactly what the satellite is debited.

The excess is recomputed every substep, so while stripping alone changes it over the interval and no gas cap binds, the fractions compose to `1 - exp(-dT / t_strip)` of the initial excess per interval, whatever the substep count; anything else that changes the satellite's excess between substeps, or a binding gas cap, breaks that composition. `t_strip = Rvir / Vvir` is the satellite's own dynamical time in code time units (the unit of `dT`), the float quotient of the float `Rvir` and `Vvir`, as SAGE26 stores them; when `Rvir` or `Vvir` is not positive the fraction is 1 and the whole excess goes. The core updates a satellite's `Rvir` and `Vvir` only at a snapshot where its `Mvir` grows, as SAGE26 does, so `t_strip` belongs to the subhalo as it was at the last snapshot its mass grew.

The substep `dt` is the satellite's own `dT` divided by the substep count (`shared/time_parity.h`). At the core's first-snapshot boundary state (stored `SnapNum` below 0 with `dT` not positive) the module strips nothing; any other non-positive `dT` makes `process()` fail with an error naming the halo, its `SnapNum` and its `dT`.

The source is the satellite's CGM if the satellite is in `Regime` 0 and its hot gas otherwise, and the destination is the central's CGM if the FoF central is in `Regime` 0 and its hot gas otherwise, chosen independently. A satellite keeps the `Regime` it had (`sage26rate_determine_regime` classifies centrals only), so its gas sits in the reservoir that regime names and stripping takes from that one.

The float `Mvir`, `Rvir` and `Vvir`, and the `Rvir` and `Vvir` of the last growth, are marked `SAGE parity:` in the source.

Because the FoF central is normally processed earlier in the galaxy loop, it has already cooled before its satellites strip, so the stripped gas reaches the central's selected reservoir (its CGM with the central's `Regime` 0, its hot gas otherwise) and cools on the next substep, not the current one.

## Processing Contract

- Supported mode: `process_by_galaxy`, expected in `galaxy_physics` before cooling and star formation
- Receives one galaxy at a time and transfers the stripped gas to the FoF central through `ctx->central_galaxy`. It runs by galaxy, though it changes the central, because SAGE26 strips each satellite immediately before that satellite cools.

## Ordering

`init()` checks only its parameter and refuses no placement or partner. Advisory:

- Run before the cooling modules in the by-galaxy order; the stripped gas then waits in the central's reservoir until the next substep.
- Without `sage26rate_reionization`, a satellite whose `HaloBaryonFraction` holds its unset value -1.0 uses `GlobalBaryonFraction`.
- A run without `sage26rate_determine_regime` is not refused here (`sage26rate_regime_aware_cooling` refuses it): every `Regime` keeps its creation value -1, so the gas moves hot to hot.

## Properties

- Reads: `HaloNr`, `SnapNum`, `Type`, `Mvir`, `Rvir`, `Vvir`, `dT`, `HaloBaryonFraction`, `HotGas`, `MetalsHotGas`, `StellarMass`, `ColdGas`, `CGMgas`, `MetalsCGMgas`, `EjectedGas`, `BlackHoleMass`, `ICS`, `Regime` (the satellite's and the central's)
- Writes: `HotGas`, `MetalsHotGas`, `CGMgas` and `MetalsCGMgas` (the satellite's source and the central's destination)

## Parameters

- `GlobalBaryonFraction` (required, in (0, 1]): used where the satellite's `HaloBaryonFraction` is unset. The shipped run files use 0.17.

A missing key or a value outside the accepted range fails initialisation naming the parameter.

## Differences from the Parent

- **An emptied reservoir keeps no metals.** `sage26` caps the gas and its metals separately, so stripping all of the gas can leave what the subtraction of its metals rounds to, metals with no gas. Here gas that leaves entirely takes all of its metals, and a subtraction that rounds below zero leaves zero (`mimic_remove_gas`, `shared/metallicity.h`).

## Tests

- `_tests/test_unit_sage26rate_satellite_stripping.c`: an excess of half the gas, all of it and more, for each pair of the satellite's and the central's `Regime`, with metals a plain subtraction would leave behind.
