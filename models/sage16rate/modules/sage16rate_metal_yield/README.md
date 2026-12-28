# `sage16rate_metal_yield`

Rate laws of the metal yield. The stars that form in the disc make new metals. Most stay in the galaxy's cold gas, and a fraction leaves the disc with the reheated gas for the hot gas of the FoF central.

## Transfers and Laws

`Z` is the metal fraction of the galaxy's cold gas, `R` is `RecycleFraction`, `eps` is `FeedbackReheatingEpsilon`, and `f` is the fraction of the new metals that leaves the disc, which falls with the virial mass of the central's halo, in 1e10 Msun/h:

    f = FracZleaveDisk * exp(-Mvir_c / 30)

| Transfer | Kind | Coefficient |
|---|---|---|
| `to_cold_gas`: outside to `MetalsColdGas` | Source slaved to `sage16rate_star_formation.stars` | `Yield * (1 - f) * max(0, 1 - Z) / (1 - R)` |
| `to_central`: outside to the central's `MetalsHotGas` | Source slaved to `sage16rate_star_formation.stars` | `min(Yield * f, eps * max(0, 1 - Z)) / (1 - R)` |

**Slaved** means that the core multiplies the coefficient by the mass that moves into stars per unit time. The coefficient is therefore metals per unit of mass that stays in stars. `Yield` is per unit of mass formed, of which only `1 - R` stays, and the division by `1 - R` turns the one into the other.

**New metals need gas to carry them**, because the metals of a reservoir are part of its gas. In the cold gas the carrier is what is not metal already, the fraction `1 - Z`. What leaves the disc rides on the reheated gas and is never more than its metal-free part, so metals cannot reach a central without gas. `Yield` is what is made per unit of stars formed when the gas can carry it, and these limits can lower it. With them no yield raises the metals of a reservoir above its gas.

Both are 0 where there is no cold gas.

## Processing Contract

- Supported mode: `process_rates`, in the run's one rate phase, with `sage16rate_star_formation`; start-up refuses a run that configures this module without it
- Adds to the galaxy's own record and to the FoF central's, so the whole FoF group is integrated together
- Handles the stars that form in the disc. A starburst makes its own metals (`sage16rate_starburst_feedback`)

## Properties

- Reads: `ColdGas`, `MetalsColdGas`; on the central `Mvir`
- Changes, through the core: `MetalsColdGas`, and `MetalsHotGas` of the central

## Parameters

- `Yield`, from 0 to 1: metals made per unit of stars formed when the gas can carry them all
- `FracZleaveDisk`, from 0 to 1: fraction of the new metals that leaves the disc of a galaxy in a halo of low mass
- `RecycleFraction`, from 0 to below 1; `init()` refuses 1
- `FeedbackReheatingEpsilon`, from 0 to 100

## Differences from the Parent

- **Gas that is part metal gains fewer metals.** The parent adds `Yield` times the stars formed whatever the gas holds. Here the share of the disc is reduced by the factor `1 - Z`, which takes about 2% off for gas of solar metallicity, and what leaves the disc is limited by the metal-free gas that carries it.
- **The disc keeps its share when little gas is left.** The parent sends the whole yield to the central's hot gas when the cold gas is below 1e-8 (1e10 Msun/h).
- **The gas is enriched as the stars form.** The parent adds the yield at the end of the step, after the disc instability, the quasar wind and the starburst. Here those act on gas that is already enriched.

## References

- Krumholz & Dekel (2012)
- Croton et al. (2006, 2016)
