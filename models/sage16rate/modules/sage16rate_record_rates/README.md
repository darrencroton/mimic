# `sage16rate_record_rates`

Turns the masses that the rate laws moved in a snapshot into the output rates. The rate phase gathers those masses in observers; this module runs once, after the last substep.

## Outputs

| Output | Gains |
|---|---|
| `StarFormationRate` | `DiscStarsFormed / ((1 - RecycleFraction) * dT)` |
| `SupernovaOutflowRate` | `ReheatedGas / dT` |
| `Cooling` | `0.5 * Vvir^2 * CooledGas / dT` |
| `Heating` | `0.5 * (1.34e5 km/s)^2 * RadioModeAccretedGas / dT` |

`dT` is the galaxy's snapshot interval, and every output is a mean over it. `StarFormationRate` and `SupernovaOutflowRate` are written in Msun/yr. `sage16rate_starburst_feedback` adds the stars and the reheated gas of each burst to the same two outputs as the burst happens, so they hold the disc and the bursts together. `DiscStarsFormed` is the mass that stays in stars; dividing by `1 - RecycleFraction` gives the mass that formed.

`Cooling` and `Heating` are powers, written as `log10(erg/s)`. `1.34e5 km/s` is the velocity whose square is twice the energy a unit of accreted mass releases, so `Heating` is the power that the accretion of the interval releases. While the present heating sets the heating radius, that is also `0.5 * Vvir^2` times the gas it keeps from cooling, per time. Where past heating has left a larger radius, more gas can be held back than the accretion of the interval pays for.

## Processing Contract

- Supported mode: `process_by_galaxy`
- Expected phase: `post_timestep`. `init()` refuses to start unless the module is configured there exactly once and nowhere else, because the observers hold the whole interval's amounts and a second pass would count them again
- Leaves a galaxy at the first snapshot of the list alone, which has no interval behind it

## Properties

- Reads: `Vvir`, `dT`, the observers of `sage16rate_star_formation`, `DiscStarsFormed` and `ReheatedGas`, and those of `sage16rate_cooling`, `CooledGas` and `RadioModeAccretedGas`
- Writes: `StarFormationRate`, `SupernovaOutflowRate`, `Cooling`, `Heating`

The observers and the outputs start every snapshot at 0. A galaxy that merges or is disrupted during the interval takes its rates with it, as in the parent.

## Parameters

- `RecycleFraction`: from 0 to below 1. `init()` refuses 1, because the first formula divides by `1 - RecycleFraction`.

## References

- Croton et al. (2006, 2016)
