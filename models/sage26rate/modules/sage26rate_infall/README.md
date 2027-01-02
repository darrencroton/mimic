# `sage26rate_infall`

Rate law of cosmological infall. It spreads the budget that `sage26rate_prepare_infall_budget` sets once per snapshot over the interval, as gas gained or lost by the FoF central.

## Transfers and Law

`I` is `InfallingGas` and `dT` the central's snapshot interval. `limited_rate(demand, content, time)` is `demand / content`, but no more than `1 / time`, and 0 when nothing is demanded (`shared/limited_rate.h`).

A halo that shrinks loses its ejected gas first, then the gas in the halo. `L` is the loss per unit time, and `rest` the part of it that the ejected gas cannot meet:

    L    = max(0, -I) / dT
    k_E  = limited_rate(L, EjectedGas, dT)
    rest = 0                               when L * dT < EjectedGas
         = max(0, L - k_E * EjectedGas)    otherwise

| Transfer | Kind | Coefficient |
|---|---|---|
| `gain_hot`: outside to `HotGas` | Source, mass per time | `max(0, I) / dT`; 0 where `Regime` is 0 |
| `gain_cgm`: outside to `CGMgas` | Source, mass per time | `max(0, I) / dT` where `Regime` is 0, else 0 |
| `hot_loss`: `HotGas` to outside | Sink, specific rate | `limited_rate(rest, HotGas + CGMgas, dT)` |
| `cgm_loss`: `CGMgas` to outside | Sink, specific rate | the same as `hot_loss` |
| `ejected_loss`: `EjectedGas` to outside | Sink, specific rate | `k_E` |

The losses act together. The halo's gas starts to go when the ejected gas can no longer meet the loss, not when it is all gone.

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

- **The halo's gas starts to go before the ejected gas is gone.** Both packages take a loss from the ejected gas first. `sage26` empties it and then turns to the hot gas or the CGM, whichever the `Regime` names. Here, once the ejected gas is less than `L * dT`, it drains on the interval `dT` and the halo's gas makes up the difference. If the ejected gas is less than the whole loss at the start of the interval, the halo loses gas from the start.
- **The hot gas and the CGM give in proportion to what they hold.** That matters only for a central with gas in both; one whose gas is all where its `Regime` says loses it from there, as in `sage26`.
- **A loss above half of the gas is not met in full.** `sage26` removes the same mass in every substep, drops what the reservoirs cannot supply, and so meets any loss up to all of the gas they hold. Here the ejected gas and the halo's gas together give what is asked until less than `L * dT` of them is left. What is left then drains on the interval `dT` and no faster, so some of it stays. With no other flow, that point comes within the interval when the loss is more than half of the gas. In both, the part of a loss that is not taken is not carried over: the next snapshot computes its budget afresh.
- **A central at the first snapshot of the list gets no gas there**, because it has no interval before it. It is budgeted at the next snapshot. `sage26` gives it the whole budget at that first snapshot.

## Tests

- `_tests/test_unit_sage26rate_infall.c`: every coefficient against values worked out by hand, for a central that holds CGM and one that holds hot gas, with a gain and with a loss that the ejected gas can meet, can meet in part or cannot meet; no demand on the halo's gas, to the last bit, while the ejected gas meets the loss; finite coefficients on degenerate rows; and the start-up check.
