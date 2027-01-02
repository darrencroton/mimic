# `sage16rate_reincorporation`

Rate law of reincorporation. Gas that supernovae ejected falls back into the hot gas of the FoF central when its halo is deep enough to hold a supernova wind.

## Transfers and Law

`t_dyn = Rvir / Vvir` is the halo's dynamical time and `Vcrit = 445.48 km/s * ReIncorporationFactor`. The 445.48 km/s is the 630 km/s of a supernova wind over the square root of 2.

| Transfer | Kind | Coefficient |
|---|---|---|
| `reincorporation`: `EjectedGas` to `HotGas` | Internal, specific rate | `(Vvir / Vcrit - 1) / t_dyn` when `Vvir > Vcrit`, else 0 |

It is 0 on satellites and orphans, and where `Vvir` or `Rvir` is not positive. The gas brings its metals with it.

## Processing Contract

- Supported mode: `process_rates`, in the run's one rate phase
- Acts on the FoF central's own reservoirs

## Properties

- Reads: `Type`, `Vvir`, `Rvir`
- Changes, through the core: `EjectedGas`, `HotGas` and their metals

## Parameters

- `ReIncorporationFactor`: above 0 and at most 10. `init()` refuses 0, because the law divides by `Vcrit`.

## Differences from the Parent

- **There is no cap.** The rate is proportional to the ejected gas, so the reservoir empties exponentially and cannot be overdrawn. The parent takes a finite amount in each substep and limits it to what is there.
- **`ReIncorporationFactor` may not be 0.** The parent accepts it.
