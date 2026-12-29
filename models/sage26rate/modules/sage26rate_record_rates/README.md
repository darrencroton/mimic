# `sage26rate_record_rates`

Writes a galaxy's output rates once per snapshot, after the last substep: from the masses that moved during the interval, and from the laws of star formation and cooling at its end.

## Means over the Interval

`dT` is the galaxy's own snapshot interval.

| Output | Value | Written in |
|---|---|---|
| `StarFormationRate` | the rate of the bursts it holds, plus `DiscStarsFormed / ((1 - R) dT)` | Msun/yr |
| `SupernovaOutflowRate` | the mass the bursts reheated, which it holds, plus `ReheatedGas`, over `dT` | Msun/yr |
| `Cooling` | `0.5 * Vvir^2 * CooledGas / dT` | log10(erg/s) |
| `Heating` | `0.5 * (1.34e5 km/s)^2 * RadioModeAccretedGas / dT` | log10(erg/s) |
| `RadioModeBHaccretionMass` | `RadioModeAccretedGas` | 1e10 Msun/h |

`DiscStarsFormed`, `ReheatedGas`, `CooledGas` and `RadioModeAccretedGas` are observers: the rate phase gathers in them the mass that the transfers of [`sage26rate_star_formation`](../sage26rate_star_formation/README.md) and [`sage26rate_cooling`](../sage26rate_cooling/README.md) move. `DiscStarsFormed` is the mass that stays in stars; over `1 - R`, with `R` the `RecycleFraction`, it is the mass that formed. `1.34e5 km/s` is the velocity whose square is twice the energy a unit of accreted mass releases, so `Heating` is the power that the accretion of the interval releases. While the present heating sets the heating radius, that is also `0.5 * Vvir^2` times the gas it keeps from cooling, per time. Where past heating has left a larger radius, more gas can be held back than the accretion of the interval pays for. During the substeps each starburst adds its rate of stars to `StarFormationRate` and the mass it reheats to `SupernovaOutflowRate`; this module adds the disc's part to each and divides the reheated mass once.

A galaxy at the first snapshot of the list has no interval behind it, and its rates are 0.

## Values at the End of the Interval

These come from the state after the last substep. The first three use the functions of the star formation law:

| Output | Value | Written in |
|---|---|---|
| `MassLoading` | the loading `eta` of the law, whether or not the galaxy forms stars; in a feedback-free burst at most `FFBMaxMassLoading` | dimensionless |
| `H2gas` | the molecular gas `M_H2` of the disc, in a feedback-free burst too | 1e10 Msun/h |
| `H1gas` | `max(0, 0.74 ColdGas - M_H2) (1 - f_ion)`, `f_ion` the ionised fraction of the disc's atomic gas | 1e10 Msun/h |

In a run without `sage26rate_star_formation` `MassLoading` is 0, because the law that defines it is absent; a starburst still reheats gas, with a loading of its own. The others use the functions of `sage26rate_cooling`:

| Output | Value | Written in |
|---|---|---|
| `CoolingRate` | flux of the hot gas and the CGM into the cold gas, heating included | Msun/Gyr |
| `mdot_stream` | the part of that flux in the hot gas's cold streams, which the radio mode does not reduce | Msun/yr |
| `mdot_cool` | the part by radiative cooling of the hot gas, heating included | Msun/yr |

`tcool`, `tff` (Gyr/h) and `RcoolToRvir` describe one reservoir: the one the galaxy's `Regime` names (0 the CGM, any other value the hot gas) if its law runs there, otherwise the other. A law runs where its reservoir holds gas and nothing it divides by is 0.

| Output | Hot gas | CGM | Neither law runs |
|---|---|---|---|
| `tcool` | `Rvir / Vvir` | cooling time | 0 |
| `tff` | -1 | free-fall time | -1 |
| `RcoolToRvir` | `rcool / Rvir`, without a limit | -1 | -1 |

In a run without `sage26rate_cooling` neither law runs.

**These values need not reproduce from the written `Rvir` and `Vvir`.** The laws use the values the core holds for a galaxy, which change only in a snapshot in which its halo's mass grows. The written columns of a central or a satellite are calculated again from the catalogue at every snapshot. `Cooling` uses the held `Vvir` too.

## Processing Contract

- Supported mode: `process_by_galaxy`
- Required phase: `post_timestep`. `init()` refuses to start unless the module is configured there exactly once and nowhere else: a second pass would add the disc's stars and divide the reheated mass again, and one inside the substeps would divide it too early
- A galaxy that merged or was disrupted in the interval is not visited, and its values go with it

## Properties

- Reads: `Mvir`, `Rvir`, `Vvir`, `dT`, `Regime`, `FFBRegime` (through the mass loading), `HotGas`, `MetalsHotGas`, `CGMgas`, `MetalsCGMgas`, `BlackHoleMass`, `Rheat`, `ColdGas`, `StellarMass`, `BulgeMass`, `DiskScaleRadius`, `DiscStarsFormed`, `ReheatedGas`, `CooledGas`, `RadioModeAccretedGas`, `StarFormationRate`, `SupernovaOutflowRate`
- Writes: `StarFormationRate`, `SupernovaOutflowRate`, `Cooling`, `Heating`, `RadioModeBHaccretionMass`, `MassLoading`, `H2gas`, `H1gas`, `CoolingRate`, `mdot_cool`, `mdot_stream`, `tcool`, `tff`, `RcoolToRvir`

## Parameters

- `RecycleFraction`, required, from 0 to below 1

The functions of `sage26rate_star_formation` and `sage26rate_cooling` use the parameters those modules load.

## Differences from the Parent

- **`MassLoading`, `H2gas` and `H1gas` describe the end of the interval.** `sage26` writes them as its last substep forms stars, from the cold gas before those stars. It sets `H2gas` to 0 in a feedback-free burst; here the molecular gas is written there too.
- **So do six outputs of the cooling.** `sage26` writes `CoolingRate`, `mdot_cool`, `mdot_stream`, `tcool`, `tff` and `RcoolToRvir` in its cooling step, so they hold what its last substep used, and where its recipe returns early some keep an older value. Here all six are set for every galaxy at every snapshot, from its final state.
- **`mdot_stream` is not reduced by heating.** By default `sage26` holds back its two parts of the hot gas's cooling alike; with its option `PublishedRadioHeating` 1, as here, only `mdot_cool`.
- **`tff` is -1 where the hot gas is described, and `RcoolToRvir` where the CGM is**, as in the parent. A galaxy of `Regime` 0 that has only hot gas is described by that gas here, which the parent does not cool.

## Tests

- `_tests/test_unit_sage26rate_record_rates.c`: the means over the interval from given masses and through the pipeline, once per snapshot; the six final values against values worked out by hand, for hot gas, CGM, both under each `Regime` and neither; the two parts of the hot gas's flux against the law's, for no, some and only cold streams; the mass loading and the two hydrogen phases against values worked out by hand; the rates of stars and outflow for the star formation of the disc, for bursts and for both; and the refused placements.

## References

- Bradley et al. (2026)
- Croton et al. (2006, 2016)
