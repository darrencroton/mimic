# `sage16rate_remember_heating`

Keeps the heating radius of the radio mode, inside which past and present heating keep a galaxy's hot gas from cooling. The radius never shrinks:

    Rheat = max(Rheat, s)
    s     = rcool * b A / C

`s`, in Mpc/h, is the radius that the present heating supports: `rcool` is the cooling radius, `A` the accretion rate of the black hole, `b` the mass kept from cooling per mass accreted, and `C` the rate at which the hot gas would cool without heating (Croton et al. 2016, equations 18 to 20). It comes from the function that [`sage16rate_cooling`](../sage16rate_cooling/README.md) itself uses, at the state the galaxy is in. That law reads `Rheat` and holds the cooling back by it.

Every galaxy with hot gas is treated, satellites and orphans included. `s` is 0 without accretion, `rcool` where the heating stops all the cooling, and 0 where `HotGas`, `Rvir`, `Vvir`, `rcool` or `C` is not positive; there `Rheat` is kept.

## Processing Contract

- Supported mode: `process_by_galaxy`
- Required phases: exactly two entries, each alone in a substep phase, one directly before the rate phase and one directly after it. `init()` refuses any other arrangement, and a run without `sage16rate_cooling`; that law refuses a run without this module

The first entry also catches what the events of the substep before, or the halo of a new snapshot, changed. The second takes the state the laws leave, before any event changes it. A peak of `s` inside a rate segment can be missed; the error vanishes as segments get shorter.

## What Happens to the Radius

It is kept across snapshots. It stays with its galaxy when the galaxy becomes a satellite or an orphan, and when its hot gas is stripped, ejected or refilled. A merger or a disruption leaves the receiving galaxy's radius as it is, and the consumed galaxy's is lost, as in the parent. It is not written to the output.

## Properties

- Reads: `Rvir`, `Vvir`, `HotGas`, `MetalsHotGas`, `BlackHoleMass`, `Rheat`
- Writes: `Rheat`

## Parameters

None of its own. The law's function uses the `RadioModeEfficiency` that `sage16rate_cooling` loads.

## Differences from the Parent

- **The radius is the published one.** By default the parent measures the heating against the cooling its radius has already reduced; with its option `PublishedRadioHeating` 1 it uses the equations above.
- **It is a module of its own.** The parent raises the radius in the module that reduces the cooling. A rate law may not write a property, so here a discrete module keeps the radius for it.
- **It is `double`**, where the parent's is `float`.

## References

- Croton et al. (2016), equations 16 to 20
