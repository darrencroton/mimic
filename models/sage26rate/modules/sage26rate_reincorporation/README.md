# `sage26rate_reincorporation`

Returns gas from the ejected reservoir of a FoF central whose virial velocity exceeds a critical velocity, following SAGE26's `reincorporate_gas`. The gas goes to the central's hot reservoir or, for a CGM-regime central, to its CGM.

## Physics

The critical velocity is `Vcrit = 354.53 * ReIncorporationFactor` km/s, from the escape-velocity argument of Croton et al. (2016), with SAGE26's ejecta velocity of about 501 km/s. A central with `Vcrit > 0`, `Vvir > Vcrit`, `Rvir > 0` and `EjectedGas > 0` reincorporates `(Vvir / Vcrit - 1) * EjectedGas / (Rvir / Vvir) * dt`, capped at its ejected gas, which takes its share of the ejected metals with it. The destination is chosen by `mimic_sage_add_gas_to_hot_reservoir` (`shared/sage_cgm_routing.h`): the CGM pair with `Regime` 0, the hot pair otherwise.

The substep `dt` is the central's `dT` divided by the substep count (`shared/time_parity.h`). At the core's first-snapshot boundary state (stored `SnapNum` below 0 with `dT` not positive) the module writes nothing; any other non-positive `dT` makes `process()` fail with an error naming the halo.

## Processing Contract

- Supported mode: `process_full_halo`, expected in `galaxy_physics` before cooling and star formation
- Receives the full FoF workspace and acts on the FoF central only

## Ordering

`init()` checks only its parameter and refuses no placement or partner. Advisory:

- Run after `sage26rate_apply_infall` (as SAGE26 does and the shipped run files order them) and before the cooling modules, so the reincorporated gas cools in the same substep.
- A run without `sage26rate_determine_regime` is not refused here (`sage26rate_regime_aware_cooling` refuses it): `Regime` keeps its creation value -1 and the gas goes to the hot reservoir.

## Properties

- Reads: `HaloNr`, `SnapNum`, `Type`, `Vvir`, `Rvir`, `dT`, `EjectedGas`, `MetalsEjectedGas`, `Regime`
- Writes: `EjectedGas`, `MetalsEjectedGas`, and `HotGas` and `MetalsHotGas` or (with `Regime` 0) `CGMgas` and `MetalsCGMgas`

## Parameters

- `ReIncorporationFactor` (required, in [0, 10]): scales the critical velocity. The shipped run files use 0.19. At 0 the module writes nothing, as SAGE26 skips reincorporation then.

A missing key or a value outside the accepted range fails initialisation naming the parameter.

## Notes

The module returns early when `EjectedGas <= 0`, where SAGE26 performs a zero-mass transfer; the only possible difference is the sign bit of an exact-zero destination field.

## Differences from the Parent

- **Emptied ejected gas keeps no metals.** `sage26` removes metals at the ejected gas's metallicity, so taking back all of the gas can leave what the subtraction rounds to, metals with no gas or a small negative mass. Here gas that leaves entirely takes all of its metals, and a subtraction that rounds below zero leaves zero (`mimic_remove_gas`, `shared/metallicity.h`).

## Tests

- `_tests/test_unit_sage26rate_reincorporation.c`: part and all of the ejected gas taken back, into the CGM and into the hot gas, with metals a plain subtraction would leave behind.
