# `sage16rate_infall`

Rate law of cosmological infall. It spreads the budget that `sage16rate_prepare_infall_budget` sets once per snapshot evenly over the interval, as gas gained or lost by the FoF central.

## Transfers and Law

`I` is `InfallingGas`, `dT` the central's snapshot interval, and `limited_rate(demand, content, time) = demand / (content + demand * time)`, which is 0 when nothing is demanded (`shared/limited_rate.h`).

| Transfer | Kind | Coefficient |
|---|---|---|
| `gain`: outside to `HotGas` | Source, mass per time | `max(0, I) / dT` |
| `hot_loss`: `HotGas` to outside | Sink, specific rate | `limited_rate(max(0, -I) / dT, HotGas + EjectedGas, dT)` |
| `ejected_loss`: `EjectedGas` to outside | Sink, specific rate | the same as `hot_loss` |

All three are 0 on satellites and orphans, and where `dT` is not positive. The gas gained carries no metals; the gas lost takes its metals with it.

## Processing Contract

- Supported mode: `process_rates`, in the run's one rate phase
- Acts on the FoF central's own reservoirs
- `init()` refuses to start unless `sage16rate_prepare_infall_budget` is in `pre_timestep` as `process_full_halo`, because `InfallingGas` is 0 without it

## Properties

- Reads: `Type`, `dT`, `InfallingGas`, `HotGas`, `EjectedGas`
- Changes, through the core: `HotGas`, `EjectedGas` and their metals

## Parameters

None.

## Differences from the Parent

- **A loss comes from both reservoirs, in proportion to what they hold.** The parent empties the ejected gas first and then takes from the hot gas.
- **A loss is spread over the interval and never takes everything.** The parent removes the same mass in every substep and sets to zero what it overdraws. Here the reservoirs drain more slowly as they empty, on the interval `dT` at the fastest. The part of a loss that is not taken is not carried over: the next snapshot computes its budget afresh.
- **A central at the first snapshot of the list gets no gas there**, because it has no interval before it. It is budgeted at the next snapshot. The parent gives it the budget at that first snapshot.
