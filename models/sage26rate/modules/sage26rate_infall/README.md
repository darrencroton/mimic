# `sage26rate_infall`

Rate law of cosmological infall. It spreads the budget that `sage26rate_prepare_infall_budget` sets once per snapshot over the interval, as gas gained or lost by the FoF central.

## Transfers and Law

`I` is `InfallingGas`, `dT` the central's snapshot interval, and `limited_rate(demand, content, time) = demand / (content + demand * time)`, which is 0 when nothing is demanded (`shared/limited_rate.h`).

| Transfer | Kind | Coefficient |
|---|---|---|
| `gain_hot`: outside to `HotGas` | Source, mass per time | `max(0, I) / dT`; 0 where `Regime` is 0 |
| `gain_cgm`: outside to `CGMgas` | Source, mass per time | `max(0, I) / dT` where `Regime` is 0, else 0 |
| `hot_loss`: `HotGas` to outside | Sink, specific rate | `limited_rate(max(0, -I) / dT, HotGas + CGMgas + EjectedGas, dT)` |
| `cgm_loss`: `CGMgas` to outside | Sink, specific rate | the same as `hot_loss` |
| `ejected_loss`: `EjectedGas` to outside | Sink, specific rate | the same as `hot_loss` |

All five are 0 on satellites and orphans, and where `dT` is not positive. The gas gained carries no metals; the gas lost takes its metals with it.

## Processing Contract

- Supported mode: `process_rates`, in the run's one rate phase
- Acts on the FoF central's own reservoirs
- `init()` refuses to start unless `sage26rate_prepare_infall_budget` is in `pre_timestep` as `process_full_halo`, because `InfallingGas` is 0 without it
- A run without `sage26rate_determine_regime` is not refused here: `Regime` keeps its creation value -1 and every gain goes to the hot gas

## Properties

- Reads: `Type`, `dT`, `InfallingGas`, `Regime`, `HotGas`, `CGMgas`, `EjectedGas`
- Changes, through the core: `HotGas`, `CGMgas`, `EjectedGas` and their metals

## Parameters

None.

## Differences from the Parent

- **A loss comes from all three reservoirs, in proportion to what they hold.** `sage26` empties the ejected gas first and then takes from the hot gas or the CGM, whichever the `Regime` names.
- **A loss is spread over the interval and never takes everything.** `sage26` removes the same mass in every substep and drops what the reservoirs cannot supply. Here they drain more slowly as they empty, on the interval `dT` at the fastest. The part of a loss that is not taken is not carried over: the next snapshot computes its budget afresh.
- **A central at the first snapshot of the list gets no gas there**, because it has no interval before it. It is budgeted at the next snapshot. `sage26` gives it the whole budget at that first snapshot.

## Tests

- `_tests/test_unit_sage26rate_infall.c`: every coefficient against values worked out by hand, for a central of either `Regime`, with a gain, a loss smaller than the gas and a loss larger than it; finite coefficients on degenerate rows; and the start-up check.
