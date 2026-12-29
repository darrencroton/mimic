# `sage16rate_stripping`

Rate law of stripping. A Type 1 satellite that holds more baryons than its halo's share loses the excess from its hot gas, which goes to the hot gas of the FoF central.

## Transfers and Law

`E` is the satellite's own baryons (its six reservoirs) less `f_b * Mvir`, where `f_b` is its `HaloBaryonFraction`, or `GlobalBaryonFraction` where that is not positive. `dT` is the satellite's snapshot interval, and `limited_rate(demand, content, time)` is `demand / content`, but no more than `1 / time`, and 0 when nothing is demanded (`shared/limited_rate.h`).

| Transfer | Kind | Coefficient |
|---|---|---|
| `stripping`: `HotGas` to the central's `HotGas` | Internal, specific rate | `limited_rate(max(0, E) / dT, HotGas, dT)` |

It is 0 on centrals and orphans, and where `dT` is not positive. A positive excess leaves the hot gas at the rate `E / dT` while there is more hot gas than `E`, and at `HotGas / dT` otherwise. `E` is taken at the state being integrated, so it shrinks as the gas leaves. The gas takes its metals with it.

## Processing Contract

- Supported mode: `process_rates`, in the run's one rate phase
- Takes from the satellite's own record and gives to the FoF central's, so the whole FoF group is integrated together

## Properties

- Reads: `Type`, `dT`, `Mvir`, `HaloBaryonFraction`, `HotGas`, `ColdGas`, `EjectedGas`, `StellarMass`, `BlackHoleMass`, `ICS`
- Changes, through the core: `HotGas` and its metals, on the satellite and on the central

## Parameters

- `GlobalBaryonFraction`

## Differences from the Parent

- **The law does not depend on the number of substeps.** The parent strips 1/N of the excess in each of N substeps and recomputes the excess every time, so the fraction it strips in an interval depends on N. Here the law is followed through the interval. The integrated result still has a small dependence on N, through the integrator's error and through the events, which act once in each substep. In the exact solution a satellite that nothing else feeds loses at most a fraction 1 - 1/e of its hot gas in it.
- **There is no cap.** The hot gas drains on the interval `dT` at the fastest, so it cannot be overdrawn. The parent limits the gas and the metals it strips to what is there.
