# `sage26rate_record_rates`

Writes a galaxy's output rates once per snapshot, after the last substep: from the masses that moved during the interval, and from the cooling law at its end.

## Means over the Interval

`dT` is the galaxy's own snapshot interval.

| Output | Value | Written in |
|---|---|---|
| `Cooling` | `0.5 * Vvir^2 * CooledGas / dT` | log10(erg/s) |
| `Heating` | `0.5 * (1.34e5 km/s)^2 * RadioModeAccretedGas / dT` | log10(erg/s) |
| `RadioModeBHaccretionMass` | `RadioModeAccretedGas` | 1e10 Msun/h |
| `SupernovaOutflowRate` | the reheated mass it holds, over `dT` | Msun/yr |

`CooledGas` and `RadioModeAccretedGas` are observers: the rate phase gathers in them the mass that the transfers of [`sage26rate_cooling`](../sage26rate_cooling/README.md) move. `1.34e5 km/s` is the velocity whose square is twice the energy a unit of accreted mass releases, so `Heating` is also `0.5 * Vvir^2` times the gas kept from cooling, per time. During the substeps the supernova modules and the starbursts add the mass they reheat to `SupernovaOutflowRate`, and this module divides the sum once.

A galaxy at the first snapshot of the list has no interval behind it, and its four values are 0.

## Values at the End of the Interval

These come from the state after the last substep, through the functions of `sage26rate_cooling`.

| Output | Value | Written in |
|---|---|---|
| `CoolingRate` | flux of the hot gas and the CGM into the cold gas, heating included | Msun/Gyr |
| `mdot_stream`, `mdot_cool` | the hot gas's part of that flux, split between the cold streams and the rest in the proportion they have in its rate without heating | Msun/yr |

`tcool`, `tff` (Gyr/h) and `RcoolToRvir` describe one reservoir: the one the galaxy's `Regime` names (0 the CGM, any other value the hot gas) if its law runs there, otherwise the other. A law runs where its reservoir holds gas and nothing it divides by is 0.

| Output | Hot gas | CGM | Neither law runs |
|---|---|---|---|
| `tcool` | `Rvir / Vvir` | cooling time | 0 |
| `tff` | -1 | free-fall time | -1 |
| `RcoolToRvir` | `rcool / Rvir`, without a limit | -1 | -1 |

In a run without `sage26rate_cooling` neither law runs.

## Processing Contract

- Supported mode: `process_by_galaxy`
- Required phase: `post_timestep`. `init()` refuses to start unless the module is configured there exactly once and nowhere else: a second pass would divide the reheated mass again, and one inside the substeps would divide it too early
- A galaxy that merged or was disrupted in the interval is not visited, and its values go with it

## Properties

- Reads: `Mvir`, `Rvir`, `Vvir`, `dT`, `Regime`, `HotGas`, `MetalsHotGas`, `CGMgas`, `MetalsCGMgas`, `BlackHoleMass`, `CooledGas`, `RadioModeAccretedGas`, `SupernovaOutflowRate`
- Writes: `Cooling`, `Heating`, `RadioModeBHaccretionMass`, `SupernovaOutflowRate`, `CoolingRate`, `mdot_cool`, `mdot_stream`, `tcool`, `tff`, `RcoolToRvir`

## Parameters

None of its own. The functions of `sage26rate_cooling` use the parameters that module loads.

## Differences from the Parent

- **Six outputs describe the end of the interval.** `sage26` writes `CoolingRate`, `mdot_cool`, `mdot_stream`, `tcool`, `tff` and `RcoolToRvir` in its cooling step, so they hold what its last substep used, and where its recipe returns early some keep an older value. Here all six are set for every galaxy at every snapshot, from its final state.
- **`tff` is -1 where the hot gas is described, and `RcoolToRvir` where the CGM is**, as in the parent. A galaxy of `Regime` 0 that has only hot gas is described by that gas here, which the parent does not cool.

## Tests

- `_tests/test_unit_sage26rate_record_rates.c`: the means over the interval from given masses and through the pipeline, once per snapshot; the six final values against values worked out by hand, for hot gas, CGM, both under each `Regime` and neither; the outflow rate for the star formation of the disc and for bursts; and the refused placements.

## References

- Croton et al. (2006, 2016)
