# `sage26rate_stripping`

Rate law of stripping. A Type 1 satellite that holds more baryons than its halo's share loses the excess from its hot gas and its CGM, which goes to the diffuse gas of the FoF central: its CGM or its hot gas.

## Transfers and Law

`E` is what the satellite's own baryons (its seven reservoirs) exceed `f_b * Mvir` by, or 0. `f_b` is its `HaloBaryonFraction`, used even when it is 0, or `GlobalBaryonFraction` where that holds its unset value -1. `t_dyn = Rvir / Vvir` is the dynamical time of the satellite's halo, and `limited_rate(demand, content, time)` is `demand / content`, but no more than `1 / time`, and 0 when nothing is demanded (`shared/limited_rate.h`).

All four transfers are internal, from the satellite's record to the central's. Their coefficients are specific rates, and those that are not 0 are one rate, `k = limited_rate(E / t_dyn, HotGas + CGMgas, t_dyn)`.

| Transfer | Central's `Regime` 0 | Central's `Regime` not 0 |
|---|---|---|
| `hot_to_hot`: `HotGas` to the central's `HotGas` | 0 | `k` |
| `hot_to_cgm`: `HotGas` to the central's `CGMgas` | `k` | 0 |
| `cgm_to_hot`: `CGMgas` to the central's `HotGas` | 0 | `k` |
| `cgm_to_cgm`: `CGMgas` to the central's `CGMgas` | `k` | 0 |

They are 0 on centrals and orphans, and where `Rvir` or `Vvir` is not positive. `E` is taken at the state being integrated, so it shrinks as the gas leaves. A positive excess leaves at the rate `E / t_dyn` while it is less than the diffuse gas, and the diffuse gas drains on `t_dyn` where it is not. The gas takes its metals with it. The transfers run on the satellite's clock.

The core updates a satellite's `Rvir` and `Vvir` only at a snapshot where its `Mvir` grows, so `t_dyn` belongs to the subhalo as it was at the last snapshot its mass grew.

## Processing Contract

- Supported mode: `process_rates`, in the run's one rate phase
- Takes from the satellite's own record and gives to the FoF central's, so the whole FoF group is integrated together
- Reads the central's `Regime`, never the satellite's
- A run without `sage26rate_determine_regime` is not refused here: `Regime` keeps its creation value -1 and the gas joins the central's hot gas

## Properties

- Reads: `Type`, `Mvir`, `Rvir`, `Vvir`, `HaloBaryonFraction`, `HotGas`, `CGMgas`, `ColdGas`, `EjectedGas`, `StellarMass`, `BlackHoleMass`, `ICS`; the central's `Regime`
- Changes, through the core: `HotGas`, `CGMgas` and their metals, on the satellite and on the central

## Parameters

- `GlobalBaryonFraction`: above 0 and at most 1. The shipped run files use 0.17.

## Differences from the Parent

- **Gas is stripped wherever it sits.** `sage26` takes the excess from the one reservoir the satellite's own `Regime` names, and leaves the other alone.
- **There is no cap.** The parent removes `E (1 - exp(-dt / t_dyn))` in each substep, limited to the gas of that reservoir. For a short substep that is the rate `E / t_dyn`, which this law has too while the excess is less than the diffuse gas. Where the excess is larger, the parent goes on at `E / t_dyn` until it has emptied the reservoir; here the diffuse gas drains on `t_dyn` and is never overdrawn.
- **Nothing is stripped where `Rvir` or `Vvir` is not positive.** The parent strips the whole excess there.

## Tests

- `_tests/test_unit_sage26rate_stripping.c`: every coefficient against values worked out by hand, for a central of either `Regime`, with gas in both of the satellite's reservoirs, an unset `HaloBaryonFraction` and an excess below, equal to and above the diffuse gas; each reservoir's part in the excess; and finite coefficients on degenerate rows.
