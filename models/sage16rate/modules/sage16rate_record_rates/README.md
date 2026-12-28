# `sage16rate_record_rates`

Turns the masses that the rate laws moved in a snapshot into the output rates. The rate phase gathers those masses in observers; this module runs once, after the last substep.

## Outputs

| Output | Gains |
|---|---|
| `Cooling` | `0.5 * Vvir^2 * CooledGas / dT` |
| `Heating` | `0.5 * (1.34e5 km/s)^2 * RadioModeAccretedGas / dT` |

`dT` is the galaxy's snapshot interval. Both outputs are mean powers over it, written as `log10(erg/s)`. `1.34e5 km/s` is the velocity whose square is twice the energy a unit of accreted mass releases, so `Heating` is also `0.5 * Vvir^2` times the gas kept from cooling, per time.

## Processing Contract

- Supported mode: `process_by_galaxy`
- Expected phase: `post_timestep`. `init()` refuses to start unless the module is configured there exactly once and nowhere else, because the observers hold the whole interval's amounts and a second pass would count them again
- Leaves a galaxy at the first snapshot of the list alone, which has no interval behind it

## Properties

- Reads: `Vvir`, `dT`, and the observers of `sage16rate_cooling`, `CooledGas` and `RadioModeAccretedGas`
- Writes: `Cooling`, `Heating`

The observers and the outputs start every snapshot at 0. A galaxy that merges or is disrupted during the interval takes its rates with it, as in the parent.

## Parameters

None.

## References

- Croton et al. (2006, 2016)
