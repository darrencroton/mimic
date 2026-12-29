# `sage16rate_star_formation`

Rate laws of star formation and supernova feedback. Cold gas above a critical mass forms stars. Their supernovae reheat more of the cold gas, which joins the hot gas of the FoF central, and eject hot gas from the central's halo.

## Transfers and Laws

A subscript `c` marks the FoF central, which is the galaxy itself when the galaxy is the central.

    r_disc = StarFormingDiskFactor * DiskScaleRadius
    t_disc = r_disc / Vvir
    crit   = 0.19 * Vvir * r_disc
    SFR    = SfrEfficiency * max(0, ColdGas - crit) / t_disc

`SFR` is the mass of stars formed per unit time. A fraction `R = RecycleFraction` of it returns to the cold gas at once, and `eps = FeedbackReheatingEpsilon` units of cold gas are reheated per unit of stars formed.

| Transfer | Kind | Coefficient |
|---|---|---|
| `stars`: `ColdGas` to `StellarMass` | Internal, specific rate | `(1 - R) * SFR / ColdGas` |
| `reheating`: `ColdGas` to the central's `HotGas` | Internal, specific rate | `eps * SFR / ColdGas` |
| `ejection`: the central's `HotGas` to its `EjectedGas` | Internal, specific rate on the central | `limited_rate(r * D, HotGas_c, Rvir_c / 630 km/s)` |

with

    D = max(0, energy / Vvir_c^2 - eps) * SFR
    r = dT / dT_c

`energy` is the supernova energy that can eject gas per unit of stars formed: `FeedbackEjectionEfficiency` times 5e-3 supernovae per solar mass of 1e51 erg each, which is 2.51e5 (km/s)^2 times the efficiency. `D` is the gas that energy could lift out of the central's halo, less what is already reheated. At the shipped values it is 0 in haloes above 159 km/s.

`limited_rate(demand, content, time)` is `demand / content`, but no more than `1 / time`, and 0 when nothing is demanded (`shared/limited_rate.h`). The supernovae eject what they ask for until the hot gas could not meet that for the time a supernova wind of 630 km/s needs to cross the halo; what is left then leaves on that time. That time bounds each galaxy's share: several galaxies that form stars at once can drain the central faster.

**Two clocks.** Gas leaves the central over the central's snapshot interval `dT_c`, and stars form over the galaxy's own `dT`. The ratio `r` turns the demand of a satellite into one on the central's clock, so that the amount ejected matches the stars formed.

All transfers are 0 where `Vvir` or `DiskScaleRadius` is not positive, or the cold gas is not above `crit`. Ejection is also 0 where `Vvir`, `Rvir` or `dT` of the central is not positive, and where the galaxy's own `dT` is not positive, because `r` scales the demand by it. The laws hold for every galaxy, satellites and orphans included. All gas takes its metals with it.

The top of `sage16rate_star_formation.c` gives every symbol with its unit. The metals that the new stars make are the work of [`sage16rate_metal_yield`](../sage16rate_metal_yield/README.md).

## Processing Contract

- Supported mode: `process_rates`, in the run's one rate phase
- Takes from the galaxy's own cold gas, and moves gas on the FoF central's record, so the whole FoF group is integrated together
- Observers: `DiscStarsFormed` and `ReheatedGas` gather the mass that `stars` and `reheating` move in a snapshot. `sage16rate_record_rates` adds them to the outputs `StarFormationRate` and `SupernovaOutflowRate`, which hold the starbursts alone if it does not run

## Properties

- Reads: `dT`, `Vvir`, `DiskScaleRadius`, `ColdGas`; on the central `dT`, `Vvir`, `Rvir`, `HotGas`
- Changes, through the core: `ColdGas`, `StellarMass`, the central's `HotGas` and `EjectedGas`, the metals of each, `DiscStarsFormed`, `ReheatedGas`

## Parameters

- `SfrEfficiency`, from 0 to 1
- `StarFormingDiskFactor`, above 0 and at most 10. `init()` refuses 0, because the law divides by the dynamical time of the disc.
- `RecycleFraction`, from 0 to below 1. `init()` refuses 1, at which no mass would stay in stars.
- `FeedbackReheatingEpsilon`, from 0 to 100
- `FeedbackEjectionEfficiency`, from 0 to 100

## Differences from the Parent

- **There is no cap on the cold gas.** The parent scales star formation and reheating down together when a step asks for more cold gas than there is. Here both vanish as the cold gas falls to the critical mass, so they cannot use it up.
- **Ejection slows before the hot gas is gone.** The parent ejects what the supernovae ask for until the central has no hot gas left. Here, once the hot gas could no longer meet a galaxy's demand for the time a wind needs to cross the halo, that galaxy's supernovae eject what is left on that time.
- **A satellite's ejection is counted on the central's clock.** The parent removes the amount directly in each step, so it needs no ratio of intervals; the amount asked for in an interval is the same.
- **`RecycleFraction` may not be 1 and `StarFormingDiskFactor` may not be 0.** The parent accepts both.

## References

- Kauffmann (1996)
- Croton et al. (2006, 2016)
