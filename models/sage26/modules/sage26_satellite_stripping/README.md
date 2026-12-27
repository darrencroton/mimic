# `sage26_satellite_stripping`

Strips excess gas from Type 1 satellites and transfers it to the FoF central, following SAGE26's `strip_from_satellite`: hot gas to hot gas, or with `CGMrecipeOn 1` from and to the reservoir each galaxy's regime selects.

## Physics

Every live Type 1 satellite is called, whatever its gas. Each substep it gives `excess * (1 - exp(-dt / t_strip))` of gas to the central when that is positive, where `excess = baryons - HaloBaryonFraction * Mvir`, `HaloBaryonFraction` is the satellite's own (from `sage26_reionization`, used even when zero) and `baryons` is the sum of its stars, cold, hot, CGM, ejected, black-hole and ICS mass. A satellite's CGM is zero when the CGM recipe is off; with it on, a satellite keeps its CGM (`sage26_prepare_infall_budget`), so the term counts. Cold gas a satellite lost to ram pressure earlier in the same substep (`sage26_ram_pressure_stripping`, placed before this module) joins its CGM or hot gas, the reservoir this module strips from, so it can be passed to the central in the same substep (it was already counted in `baryons` as cold gas). The stripped gas is capped at the source reservoir; the metals of the uncapped gas at the source's metallicity are capped at the source's metals, and the central is credited exactly the metals the satellite is debited.

The excess is recomputed every substep, so while stripping alone changes it over the interval and no gas cap binds, the fractions compose to `1 - exp(-dT / t_strip)` of the initial excess per interval, whatever the substep count; anything else that changes the satellite's excess between substeps, or a binding gas cap, breaks that composition. A binding metal cap leaves the gas composing and lowers only the metals moved. `t_strip = Rvir / Vvir` is the satellite's own dynamical time in code time units (the unit of `dT`), the float quotient of the float `Rvir` and `Vvir`, as SAGE26 stores them; when `Rvir` or `Vvir` is not positive the fraction is 1 and the whole excess goes. The core updates a satellite's `Rvir` and `Vvir` only at a snapshot where its `Mvir` grows, as SAGE26 does, so `t_strip` belongs to the subhalo as it was at the last snapshot its mass grew.

The substep `dt` is the satellite's own `dT` divided by the substep count (`shared/time_parity.h`). At the core's first-snapshot boundary state (stored `SnapNum` below 0 with `dT` not positive) the module strips nothing; any other non-positive `dT` makes `process()` fail with an error naming the halo, its `SnapNum` and its `dT`.

With `CGMrecipeOn 1` the source is the satellite's CGM if the satellite is in `Regime` 0 and its hot gas otherwise, and the destination is the central's CGM if the FoF central is in `Regime` 0 and its hot gas otherwise, chosen independently. A satellite keeps the `Regime` it had (`sage26_determine_regime` classifies centrals only), so its gas sits in the reservoir that regime names and stripping takes from that one. With `CGMrecipeOn 0` both are the hot gas.

The float `Mvir`, `Rvir`, `Vvir` and baryon sum, and the `Rvir` and `Vvir` of the last growth, are marked `SAGE parity:` in the source.

Because the FoF central is normally processed earlier in the galaxy loop, it has already cooled before its satellites strip, so the stripped gas reaches the central's selected reservoir (its hot gas, or its CGM with `CGMrecipeOn 1` and the central's `Regime` 0) and cools on the next substep, not the current one.

## Processing Contract

- Supported mode: `process_by_galaxy`, expected in `galaxy_physics` before cooling and star formation
- Receives one galaxy at a time and transfers the stripped gas to the FoF central through `ctx->central_galaxy`. It runs by galaxy, though it changes the central, because SAGE26 strips each satellite immediately before that satellite cools.

## Ordering

`init()` checks only its two parameters and refuses no placement or partner. Advisory:

- Run before the cooling modules in the by-galaxy order; the stripped gas then waits in the central's reservoir until the next substep.
- Without `sage26_reionization`, a satellite whose `HaloBaryonFraction` holds its unset value -1.0 uses `GlobalBaryonFraction`.
- `CGMrecipeOn 1` without `sage26_determine_regime` is not refused: every `Regime` keeps its creation value -1, so the gas moves hot to hot.

## Properties

- Reads: `HaloNr`, `SnapNum`, `Type`, `Mvir`, `Rvir`, `Vvir`, `dT`, `HaloBaryonFraction`, `HotGas`, `MetalsHotGas`, `StellarMass`, `ColdGas`, `CGMgas`, `MetalsCGMgas`, `EjectedGas`, `BlackHoleMass`, `ICS`, `Regime` (the satellite's and the central's, with `CGMrecipeOn 1`)
- Writes: `HotGas`, `MetalsHotGas`, and with `CGMrecipeOn 1` `CGMgas` and `MetalsCGMgas` (the satellite's source and the central's destination)

## Parameters

- `GlobalBaryonFraction` (required, in (0, 1]): used where the satellite's `HaloBaryonFraction` is unset. The shipped run files use 0.17, and the mini-Uchuu files 0.15.
- `CGMrecipeOn` (required, 0 or 1): 1 (the shipped value) selects source and destination by regime; 0 strips hot gas to hot gas.

A missing key or a value outside the accepted range fails initialisation naming the parameter.

## Tests

- `_tests/test_unit_sage26_satellite_stripping.c`:
  - `test_no_stripping_when_below_threshold`: a satellite under its baryon allowance neither loses nor gives gas or metals.
  - `test_stripped_fraction_follows_elapsed_time`: the stripped fraction at stated `dT`, substep counts, `Rvir` and `Vvir` (and the whole excess at a non-positive `Rvir` or `Vvir`), with the satellite's loss equal to the central's gain.
  - `test_metal_transfer_all_regimes`: the metal credit equal to the debit where a cap binds.
  - `test_zero_hot_gas_no_stripping`: a satellite with no hot gas moves nothing and turns nothing non-finite.
  - `test_unstripped_types_skipped`: a Type 0, 2 or 3 row is not stripped.
  - `test_null_galaxy_handling`: a NULL satellite galaxy, context or central, or a central without a galaxy, moves nothing; `ngal` other than 1 is an error.
  - `test_interval_ok_strips`, `test_interval_skip_initial_strips_nothing` and `test_interval_invalid_is_an_error`: the three interval states (a positive interval, the first-snapshot sentinel stripping nothing, and an invalid interval failing with an error naming the halo).
  - `test_cgm_stripping_source_and_destination`: the four regime source and destination combinations at `CGMrecipeOn 1`, against `CGMrecipeOn 0`.
  - `test_cgm_stripping_metals_above_gas`: the same combinations with source metals above source gas and both caps binding.
  - `test_strip_time_is_a_float_division`: the stripping time is a float division, as SAGE26 computes it.
  - `test_halo_baryon_fraction_sentinel`: `HaloBaryonFraction` -1 selects `GlobalBaryonFraction`; any other value, zero included, is the satellite's own.
- `../_tests/test_unit_mixed_dt_parity.c`: the stripped gas follows the satellite's own `dT` against the closed form, not the context's substep `dt`.
- `_tests/test_integration_sage26_satellite_stripping.py` (`test_stripping_moves_gas_to_centrals`): the infall pipeline run without and with the module, checking that satellites and orphans hold less hot gas, centrals more, and the total hot gas is conserved to within the infall budget's rebalancing.
- The `CGMrecipeOn` refusals are covered at package level by `../_tests/test_unit_sage26_parameter_refusals.c`.
