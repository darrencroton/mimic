# `sage_radio_mode_heating`

Suppresses cooling through AGN radio-mode heating. The selected accretion/heating prescription is controlled by `AGNrecipe`.

## Physics

The black hole accretes hot gas at the rate the recipe gives, limited to the Eddington rate, and each unit of accreted mass keeps `b = (1.34e5 km/s / Vvir)^2` units of gas from cooling (a radiative efficiency of 0.1). The heating radius `Rheat` marks the part of the halo that is kept hot: gas inside it does not cool, and it never shrinks.

### Default: SAGE's code

In each substep the module first reduces the cooling mass by the factor `1 - Rheat / Rcool`, with the `Rheat` of earlier substeps, or to zero when `Rheat >= Rcool`. It then forms the heating, limits it to that reduced mass, and raises `Rheat` to `Rcool` times the ratio of the heating to the reduced mass when that is larger. Two consequences follow. A new radius acts only from the next substep. And under steady heating the radius moves out over successive substeps, to a limit above the published radius: with `f` the heating as a fraction of the full cooling and `r = Rheat / Rcool`, each substep takes `r` to `f / (1 - r)`. From no earlier radius (`r = 0`), for `f` up to 1/4 this converges to `(1 - sqrt(1 - 4 f)) / 2`, at most half of `Rcool`; above 1/4 it runs on to `Rcool`, where cooling stops. The pace is set by the number of substeps, not by their length, as long as the limits to the gas available do not bind.

### `PublishedRadioHeating` 1: Croton et al. (2016), equations 16 to 20

The paper measures the heating against the cooling rate of its equation 6 alone. For a galaxy with `HotGas`, `Rvir`, `Vvir` and `Rcool` all positive, with every rate taken from the galaxy as the module receives it:

```text
t_dyn    = Rvir / Vvir
C        = HotGas / t_dyn                         when Rcool > Rvir
         = (HotGas / Rvir) * Rcool / (2 t_dyn)    otherwise
A        = min(Bondi, Eddington, C / b)
Rheat    = max(Rheat, Rcool * b A / C)
accreted = min(A dt, HotGas)
cooled   = min(HotGas - accreted, C dt * max(0, 1 - Rheat / Rcool))    with the new Rheat
```

`C` is the cooling rate before the budget's limit to the hot gas available, `A` the black hole's accretion rate, with the Bondi rate scaled by `RadioModeEfficiency`, and `dt` the galaxy's substep, all in code units. `accreted` moves from the hot gas to the black hole and takes its share of the metals out of `MetalsHotGas`, `Heating` gains `0.5 b accreted Vvir^2 / dT`, and `cooled` replaces `CoolingGas`. Under steady heating `Rheat` is reached in one substep and stays, and it does not depend on `dt`: the limits to the gas available act on the masses only. Where any of the four quantities is not positive nothing is accreted or cooled and `Rheat` is kept.

The upper limit `C / b` on `A` is the one SAGE's code applies to its heating, which it holds to the cooling, here measured against the full cooling; the paper states none. Without it `Rheat` could pass the cooling radius of the moment.

## Processing Contract

- Supported mode: `process_by_galaxy`
- Expected phase: `galaxy_physics`, after `sage_calculate_cooling_budget` and before `sage_apply_cooling`
- Receives one galaxy at a time

## Properties

- Reads: `Type`, `HaloNr`, `SnapNum`, `dT`, `Mvir`, `Vvir`, `Rvir`, `CoolingGas`, `BlackHoleMass`, `HotGas`, `MetalsHotGas`, `CoolingLambda`, `Rheat`, `Rcool`
- Writes: `CoolingGas`, `BlackHoleMass`, `HotGas`, `MetalsHotGas`, `Rheat`, `Heating`

## Parameters

- `RadioModeEfficiency`: scales the accretion rate of the empirical and Bondi recipes. `init()` accepts 0 to 1, and 0 to 10 with `PublishedRadioHeating` 1. Under sustained heating the published form suppresses less cooling or as much at the same efficiency; a first substep of heating suppresses more, because its radius acts at once.
- `AGNrecipe`: 0 off, 1 empirical, 2 Bondi, 3 cold cloud.
- `PublishedRadioHeating` (optional): 0, the value when it is absent, is SAGE's heating; 1 is the published heating above, which needs `AGNrecipe` 2. `init()` refuses any other value, and 1 with any other recipe. No shipped run file sets it.

## Ordering

**Enforced at init (fails with ERROR if violated), each only when the partner is configured:**

1. `sage_calculate_cooling_budget` must precede this module (both `process_by_galaxy`) in the same substep phase, so `CoolingGas`, `CoolingLambda`, `Rcool`, and the previous `Rheat` hold this substep's values.
2. This module must precede `sage_apply_cooling` in the same substep phase, so the apply step commits the suppressed cooling budget rather than the raw cooling budget.

## Notes

`CoolingGas` remains a transport budget after this module.

## References

- Croton et al. (2006), MNRAS 365, 11
- Croton et al. (2016), ApJS 222, 22 (arXiv:1601.04709)
