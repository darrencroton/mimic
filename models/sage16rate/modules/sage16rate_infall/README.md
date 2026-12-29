# `sage16rate_infall`

Rate law of cosmological infall. It spreads the budget that `sage16rate_prepare_infall_budget` sets once per snapshot evenly over the interval, as gas gained or lost by the FoF central.

## Transfers and Law

`I` is `InfallingGas` and `dT` the central's snapshot interval. `limited_rate(demand, content, time)` is `demand / content`, but no more than `1 / time`, and 0 when nothing is demanded (`shared/limited_rate.h`).

A halo that shrinks loses its ejected gas first, then its hot gas. `L` is the loss per unit time, and `rest` the part of it that the ejected gas cannot meet:

    L    = max(0, -I) / dT
    k_E  = limited_rate(L, EjectedGas, dT)
    rest = 0                               when L * dT < EjectedGas
         = max(0, L - k_E * EjectedGas)    otherwise

| Transfer | Kind | Coefficient |
|---|---|---|
| `gain`: outside to `HotGas` | Source, mass per time | `max(0, I) / dT` |
| `hot_loss`: `HotGas` to outside | Sink, specific rate | `limited_rate(rest, HotGas, dT)` |
| `ejected_loss`: `EjectedGas` to outside | Sink, specific rate | `k_E` |

The two losses act together. The hot gas starts to go when the ejected gas can no longer meet the loss, not when it is all gone.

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

- **The hot gas starts to go before the ejected gas is gone.** Both packages take a loss from the ejected gas first. The parent empties it and then turns to the hot gas. Here, once the ejected gas is less than `L * dT`, it drains on the interval `dT` and the hot gas makes up the difference. If the ejected gas is less than the whole loss at the start of the interval, both reservoirs lose gas from the start.
- **A loss above half of the gas is not met in full.** The parent removes the same mass in every substep, sets to zero what it overdraws, and so meets any loss up to all of the gas. Here the ejected and the hot gas together give what is asked until less than `L * dT` of them is left. What is left then drains on the interval `dT` and no faster, so some of it stays. With no other flow, that point comes within the interval when the loss is more than half of the gas. In both, the part of a loss that is not taken is not carried over: the next snapshot computes its budget afresh.
- **A central at the first snapshot of the list gets no gas there**, because it has no interval before it. It is budgeted at the next snapshot. The parent gives it the budget at that first snapshot.
