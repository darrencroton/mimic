# `sage26rate_reincorporation`

Rate law of reincorporation. Gas that supernovae ejected falls back into the diffuse gas of the FoF central, its CGM or its hot gas, when its halo is deep enough to hold a supernova wind.

## Transfers and Law

`t_dyn = Rvir / Vvir` is the halo's dynamical time and `Vcrit = 354.53 km/s * ReIncorporationFactor`. The 354.53 km/s is the 501 km/s of a supernova wind over the square root of 2. As in `sage26`, it is fixed and does not follow `EtaSN` and `EnergySN`.

| Transfer | Kind | Coefficient |
|---|---|---|
| `to_hot`: `EjectedGas` to `HotGas` | Internal, specific rate | `(Vvir / Vcrit - 1) / t_dyn` when `Vvir > Vcrit`, else 0; 0 where `Regime` is 0 |
| `to_cgm`: `EjectedGas` to `CGMgas` | Internal, specific rate | the same where `Regime` is 0, else 0 |

Both are 0 on satellites and orphans, and where `Vvir` or `Rvir` is not positive. The gas brings its metals with it.

## Processing Contract

- Supported mode: `process_rates`, in the run's one rate phase
- Acts on the FoF central's own reservoirs
- A run without `sage26rate_determine_regime` is not refused here: `Regime` keeps its creation value -1 and the gas returns to the hot gas

## Properties

- Reads: `Type`, `Vvir`, `Rvir`, `Regime`
- Changes, through the core: `EjectedGas`, `HotGas`, `CGMgas` and their metals

## Parameters

- `ReIncorporationFactor`: above 0 and at most 10. `init()` refuses 0, because the law divides by `Vcrit`. The shipped run files use 0.19.

## Differences from the Parent

- **There is no cap.** The rate is proportional to the ejected gas, so the reservoir empties exponentially and cannot be overdrawn. `sage26` takes a finite amount in each substep and limits it to what is there.
- **`ReIncorporationFactor` may not be 0.** `sage26` accepts it and then returns nothing. To switch reincorporation off, leave this module and its parameter out of the run file.

## Tests

- `_tests/test_unit_sage26rate_reincorporation.c`: both coefficients against values worked out by hand, for a central of either `Regime`, above, at and below `Vcrit`; finite coefficients on degenerate rows; and the refusal of a factor of 0 at start-up.
